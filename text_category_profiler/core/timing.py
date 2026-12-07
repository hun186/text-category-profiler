"""Dependency-free legacy clock and elapsed-time helpers."""


def format_local_time(FMT, clock):
    return clock.strftime(FMT, clock.localtime())


def show_legacy_elapsed_time(start_time, clock):
    elapsed_time = clock.time() - start_time
    print("It has been passed for {:.4f} seconds".format(elapsed_time))


def show_step_cost_time(start_time, JobName, clock):
    elapsed_time = clock.time() - start_time
    print("It cost {:.4f} seconds for this job {}".format(elapsed_time, JobName))
