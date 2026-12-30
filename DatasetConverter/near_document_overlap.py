"""Select cross-split candidates from an authorized, offline full-document export."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from BertScript.autobiographical_validation import _unique_object
from BertScript.evaluation_legacy_results import _regular_copy_state

SPLITS = {"train", "dev", "test"}
LIMITS = {"documents": 4_000, "manifest_bytes": 24 * 1024 * 1024,
          "line_bytes": 512 * 1024, "distinct_grams": 400_000,
          "anchors_per_document": 24, "anchor_postings": 32,
          "anchor_hits": 2_000_000, "scored_pairs": 40_000,
          "intersection_probes": 12_000_000, "reported_pairs": 200}
OPAQUE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _documents(path):
    path = Path(path)
    state = _regular_copy_state(path)
    if path.stat().st_size > LIMITS["manifest_bytes"]:
        raise ValueError("manifest exceeds byte limit")
    documents = []
    seen = set()
    total_bytes = total_grams = 0
    with path.open("rb") as source:
        while line := source.readline(LIMITS["line_bytes"] + 1):
            total_bytes += len(line)
            if len(line) > LIMITS["line_bytes"] or total_bytes > LIMITS["manifest_bytes"]:
                raise ValueError("manifest exceeds byte limit")
            if len(documents) >= LIMITS["documents"]:
                raise ValueError("manifest exceeds document limit")
            try:
                row = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_object)
            except (ValueError, RecursionError):
                raise ValueError("invalid UTF-8 document manifest row") from None
            if (not isinstance(row, dict) or set(row) != {"id", "split", "text"}
                    or not isinstance(row["id"], str) or not OPAQUE_ID.fullmatch(row["id"])
                    or row["id"] in seen or not isinstance(row["split"], str)
                    or row["split"] not in SPLITS or not isinstance(row["text"], str)):
                raise ValueError("invalid or duplicate full-document manifest entry")
            normalized = "".join(unicodedata.normalize("NFKC", row["text"]).casefold().split())
            try:
                normalized.encode("utf-8")
            except UnicodeError:
                raise ValueError("invalid Unicode in document text") from None
            grams = {normalized[index:index + 3] for index in range(len(normalized) - 2)}
            total_grams += len(grams)
            if total_grams > LIMITS["distinct_grams"]:
                raise ValueError("manifest exceeds total character trigram limit")
            seen.add(row["id"])
            documents.append((row["id"], row["split"], grams))
    if not documents or _regular_copy_state(path) != state:
        raise ValueError("empty or changed manifest")
    return sorted(documents, key=lambda row: row[0])


def _anchors(grams):
    return sorted(grams, key=lambda gram: (hashlib.blake2b(gram.encode(), digest_size=8).digest(), gram))[
        :LIMITS["anchors_per_document"]]


def audit_near_documents(path):
    """Return lexical candidates and any limits reached without returning text."""
    documents = _documents(path)
    postings = defaultdict(list)
    dropped = set()
    for index, (_, _, grams) in enumerate(documents):
        for gram in _anchors(grams):
            if gram in dropped:
                continue
            if len(postings[gram]) >= LIMITS["anchor_postings"]:
                del postings[gram]
                dropped.add(gram)
            else:
                postings[gram].append(index)

    pairs = set()
    matches = []
    work = probes = 0
    exhausted = False
    for index, (source_id, split, grams) in enumerate(documents):
        for gram in sorted(grams):
            for other in postings.get(gram, ()):
                work += 1
                if work > LIMITS["anchor_hits"]:
                    exhausted = True
                    break
                other_id, other_split, other_grams = documents[other]
                if split == other_split:
                    continue
                pair = (min(index, other), max(index, other))
                if pair in pairs:
                    continue
                smaller = min(len(grams), len(other_grams))
                if len(pairs) >= LIMITS["scored_pairs"] or probes + smaller > LIMITS["intersection_probes"]:
                    exhausted = True
                    break
                probes += smaller
                pairs.add(pair)
                shared = len(grams & other_grams)
                jaccard = shared / (len(grams) + len(other_grams) - shared)
                containment = shared / smaller
                if shared >= 3 and (jaccard >= 0.65 or containment >= 0.85):
                    first, second = sorted(((source_id, split), (other_id, other_split)))
                    matches.append({"first_id": first[0], "first_split": first[1],
                                    "second_id": second[0], "second_split": second[1],
                                    "shared_trigrams": shared, "jaccard": round(jaccard, 6),
                                    "shorter_containment": round(containment, 6)})
            if exhausted:
                break
        if exhausted:
            break

    matches.sort(key=lambda row: (-row["jaccard"], -row["shorter_containment"],
                                  row["first_id"], row["second_id"]))
    return {"schema_version": 1, "scope": "CROSS_SPLIT_LEXICAL_CANDIDATES",
            "documents_by_split": {split: sum(row[1] == split for row in documents)
                                   for split in sorted(SPLITS)},
            "documents_with_fewer_than_three_trigrams": sum(len(row[2]) < 3 for row in documents),
            "common_anchors_skipped": len(dropped), "work_limit_reached": exhausted,
            "scored_pairs": len(pairs), "matching_candidates": len(matches),
            "candidates": matches[:LIMITS["reported_pairs"]], "limits": dict(LIMITS)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path, help="Explicit offline UTF-8 JSONL document export")
    args = parser.parse_args(argv)
    try:
        result = audit_near_documents(args.manifest)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
