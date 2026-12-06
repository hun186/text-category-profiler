"""Dependency-free legacy clock and elapsed-time helpers."""


def format_local_time(FMT, clock):
    return clock.strftime(FMT, clock.localtime())


def show_legacy_elapsed_time(start_time, clock):
    elapsed_time = clock.time() - start_time
    print("It has been passed for {:.4f} seconds".format(elapsed_time))
