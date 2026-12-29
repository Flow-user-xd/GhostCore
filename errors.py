"""What the parts of the server say when something cannot be done."""


class ApiError(Exception):
    """An answer other than "fine": the status code, a sentence for the person, and more fields if the dashboard needs them."""

    def __init__(self, status, text, **more):
        super().__init__(text)
        self.status, self.more = status, more
