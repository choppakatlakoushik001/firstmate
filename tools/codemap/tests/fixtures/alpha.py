"""Fixture alpha covering all Python block types."""


class Processor:
    """Sample class."""

    def helper(self, value):
        if value > 0:
            return value * 2
        elif value == 0:
            return 0
        else:
            return -1

    def run_all(self, items, mode):
        total = 0
        for item in items:
            if item > 10:
                total += self.helper(item)
        else:
            total += 1

        count = 0
        while count < 2:
            count += 1

        try:
            with open("dummy.txt", "r") as fh:
                data = fh.read()
        except OSError as err:
            data = str(err)
        finally:
            pass

        match mode:
            case "fast":
                for step in range(2):
                    total += step
            case _:
                total += 0

        return total
