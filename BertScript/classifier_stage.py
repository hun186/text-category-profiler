"""Dependency-light lifecycle boundary for the classifier stage.

The legacy entrypoint supplies the ML-specific preparation callback.  The
objects in this module deliberately keep planning separate from activation so
that directory and shell policies can be characterized without loading a
model runtime.
"""
from dataclasses import dataclass
import os
from typing import Callable, Optional, Sequence


READY_SUFFIX = "_rdy_for_RunClassfier"
RUNNING_SUFFIX = "_is_running_RunClassfier"
NEXT_SUFFIX = "_rdy_for_CombineTestResult"
PYTORCH_SCRIPT = "TextClassification_transformers.py"


@dataclass(frozen=True)
class ClassifierPlan:
    args: object
    dataset_dir: str
    output_dir: str
    command: str
    model_kind: str


def configure_pytorch_transformers_backend(environ=None):
    """Choose PyTorch-only Transformers imports for the PyTorch entrypoint.

    Transformers 4.48 can discover an installed but unusable TensorFlow build
    while importing BertModel. This is called by the *PyTorch script only*,
    before importing torch/transformers, not in the parent CLI.
    """
    if environ is None:
        environ = os.environ
    environ["USE_TF"] = "0"
    environ["USE_TORCH"] = "1"


def render_pytorch_command(args, dataset_dir, output_dir, classifier_path):
    command = f"python {classifier_path}/{PYTORCH_SCRIPT}"
    if args.train is True:
        command += " -tr True"
    if args.test is True:
        command += " -ts True"
    command += (f" -mdlDir {output_dir} -BertDataDir {dataset_dir}"
                f" -mdlType {args.ModelType} -ZeroShot {args.ActiveHTCZeroshot}"
                f" -MaxSeqLen {args.MaxSeqLength} -SaveOptimizer {args.SaveOptimizer} ")
    if getattr(args, "CapturePredictionEvidence", False):
        command += "--CapturePredictionEvidence "
    if getattr(args, "CaptureTrainingEvidence", False):
        command += "--CaptureTrainingEvidence "
    run_log = os.path.join(dataset_dir, "logs", "RunClassfier.log")
    command += f'> "{run_log}" 2>&1'
    if args.train is True:
        command += " &"
    return command + " \n\n"


def activate_classifier(plan, rename=os.rename):
    if not isinstance(plan.dataset_dir, str):
        raise ValueError("CLASSIFIER_ACTIVATION_INVALID_READY_STATE")
    # The picker may preserve an explicit trailing separator; do not normalize
    # other path spelling (notably '/' on Windows) or alter matching parents.
    ready = plan.dataset_dir.rstrip("/\\")
    if not os.path.basename(ready).endswith(READY_SUFFIX):
        raise ValueError("CLASSIFIER_ACTIVATION_INVALID_READY_STATE")
    running = ready[:-len(READY_SUFFIX)] + RUNNING_SUFFIX
    rename(ready, running)
    return ClassifierPlan(plan.args, running, plan.output_dir,
                          plan.command.replace(plan.dataset_dir, running),
                          plan.model_kind)


def run_classifier_stage(plan, *, system=os.system,
                         wait_until_stable=lambda path, **kwargs: None,
                         result_files: Sequence[str] = (), rename=os.rename,
                         warn=lambda message: None, prepare=None,
                         finalize=lambda active: None, handoff=None):
    """Activate, stop on launch/child failure, and hand off successful test work."""
    if plan.model_kind not in ("pending", "pytorch") or (plan.model_kind == "pending" and prepare is None):
        raise ValueError("CLASSIFIER_UNSUPPORTED_MODEL_KIND")
    active = activate_classifier(plan, rename=rename)
    if prepare is not None:
        prepared = prepare(active)
        active = prepared.get("plan", active)
        result_files = prepared.get("result_files", result_files)
        finalize = prepared.get("finalize", finalize)
        wait_until_stable = prepared.get("wait_until_stable", wait_until_stable)
    if active.model_kind != "pytorch":
        raise ValueError("CLASSIFIER_UNSUPPORTED_MODEL_KIND")
    try:
        status = system(active.command)
    except Exception as exc:
        warn(f"RunClassfier command failed: {exc}")
        raise
    # os.system returns a platform-specific status (POSIX wait status,
    # Windows exit code). Any nonzero value is a failure, not a reason
    # to wait on possibly incomplete prediction files.
    if status:
        message = f"RunClassfier command failed: system status={status}"
        warn(message)
        raise RuntimeError(message)
    if active.args.test is True:
        for filename in result_files:
            wait_until_stable(filename)
        finalize(active)
        if (not isinstance(active.dataset_dir, str)
                or not os.path.basename(active.dataset_dir).endswith(RUNNING_SUFFIX)):
            raise ValueError("CLASSIFIER_HANDOFF_INVALID_RUNNING_STATE")
        destination = active.dataset_dir[:-len(RUNNING_SUFFIX)] + NEXT_SUFFIX
        (handoff or rename)(active.dataset_dir, destination)
        return destination
    return active.dataset_dir


def main(argv=None, legacy_main: Optional[Callable] = None):
    """Compatibility composition hook used by ``RunClassfier.py``."""
    if legacy_main is None:
        raise RuntimeError("classifier computation adapter is required")
    return legacy_main(argv)
