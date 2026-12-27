"""Private Stage 1 lineage for loaded documents and their descendant rows."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib


DOCUMENT_COLUMN = "_stage1_document_content"
SOURCE_KINDS = ("local_text", "czj_corpus", "elasticsearch", "presliced", "unavailable")
SPLIT_STAGES = ("train_output", "dev", "test_output")
SPLIT_PAIRS = (("train_output", "dev"), ("train_output", "test_output"), ("dev", "test_output"))
MAX_DOCUMENT_MEMBERSHIPS = 1_000_000


def document_content_key(text):
    """Identify exact, nonblank local-reader text before Stage 1 cleaning."""
    if not isinstance(text, str) or not text.strip():
        return None
    return hashlib.sha256(text.encode("utf-8", errors="surrogatepass")).digest()


@dataclass(frozen=True)
class SourceRead:
    kind: str
    document: bytes | None = None
    planned_labels: tuple = ()
    segments: int = 0


class TracedRows(list):
    """Carry one source-read observation through the worker's legacy row list."""

    def __init__(self, rows, source):
        super().__init__(rows)
        self.source = source


def without_lineage(frame):
    """Project the original schema at writer and statistics boundaries."""
    if DOCUMENT_COLUMN not in frame.columns:
        return frame
    return frame.drop(columns=DOCUMENT_COLUMN)


class DatasetLineage:
    def __init__(self, *, valid_label, max_labels):
        self._valid_label = valid_label
        self._max_labels = max_labels
        self._memberships = 0
        self._sources = Counter()
        self._planned_documents = defaultdict(set)
        self._unverified_reads = Counter()
        self._segments = Counter()
        self._reader_rows = Counter()
        self._reader_labels = set()
        self._observations = {}
        self._split_documents = {}

    def _label_limit(self, count):
        if count > self._max_labels:
            raise ValueError("dataset lineage label limit exceeded")

    def _reserve(self, count):
        self._memberships += count
        if self._memberships > MAX_DOCUMENT_MEMBERSHIPS:
            raise ValueError("dataset lineage document membership limit exceeded")

    def observe_readers(self, results):
        """Record cuts under planned labels and attach ancestry to trusted rows."""
        for rows, _ in results:
            read = rows.source if isinstance(rows, TracedRows) else SourceRead("unavailable")
            self._sources[read.kind] += 1
            for label in read.planned_labels:
                if not self._valid_label(label):
                    continue
                self._reader_labels.add(label)
                self._label_limit(len(self._reader_labels))
                self._segments[label] += read.segments
                if read.document is None:
                    self._unverified_reads[label] += 1
                    continue
                documents = self._planned_documents[label]
                if read.document not in documents:
                    self._reserve(1)
                    documents.add(read.document)
            for row in rows:
                label = row["OutLabel"]
                if not self._valid_label(label):
                    raise ValueError("invalid dataset observation label")
                self._reader_labels.add(label)
                self._label_limit(len(self._reader_labels))
                self._reader_rows[label] += 1
                if read.document is not None:
                    row[DOCUMENT_COLUMN] = read.document

    def observe_frame(self, name, frame, counts):
        by_label = defaultdict(Counter)
        all_documents = set()
        if DOCUMENT_COLUMN in frame:
            columns = frame[["OutLabel", DOCUMENT_COLUMN]]
            for label, key in columns.itertuples(index=False, name=None):
                if not isinstance(key, bytes) or len(key) != 32:
                    continue
                if key not in all_documents:
                    self._reserve(1)
                    all_documents.add(key)
                documents = by_label[label]
                if key not in documents:
                    self._reserve(1)
                documents[key] += 1

        per_label = []
        for label, rows in sorted(counts.items()):
            documents = by_label.get(label, {})
            per_label.append({
                "label": label,
                "documents": len(documents),
                "unverified_rows": rows - sum(documents.values()),
                "max_rows_from_document": max(documents.values(), default=0),
            })
        self._observations[name] = {
            "documents": len(all_documents),
            "unverified_rows": sum(row["unverified_rows"] for row in per_label),
            "per_label": per_label,
        }
        if name in SPLIT_STAGES:
            self._split_documents[name] = (all_documents, by_label)
        else:
            self._memberships -= len(all_documents) + sum(map(len, by_label.values()))

    def finish(self):
        overlap = []
        for left, right in SPLIT_PAIRS:
            left_all, left_labels = self._split_documents[left]
            right_all, right_labels = self._split_documents[right]
            shared = left_all & right_all
            labels = []
            if shared:
                for label in sorted(left_labels.keys() | right_labels.keys()):
                    documents = shared.intersection(left_labels.get(label, ()))
                    documents.update(shared.intersection(right_labels.get(label, ())))
                    if documents:
                        labels.append({"label": label, "documents": len(documents)})
            overlap.append({"left": left, "right": right, "documents": len(shared), "per_label": labels})
        return {
            "identity": "EXACT_LOCAL_READER_TEXT",
            "source_reads": {kind: self._sources[kind] for kind in SOURCE_KINDS},
            "reader_per_label": [
                {"label": label, "documents": len(self._planned_documents.get(label, ())),
                 "unverified_reads": self._unverified_reads[label], "segments": self._segments[label],
                 "emitted_rows": self._reader_rows[label]}
                for label in sorted(self._reader_labels)
            ],
            "observations": self._observations,
            "overlaps": overlap,
        }
