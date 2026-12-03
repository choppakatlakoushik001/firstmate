"""Fixture in a nested package."""


def ping():
    for i in range(3):
        if i == 2:
            return "pong"
    return "done"
