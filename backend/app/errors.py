class ToolError(Exception):
    """A problem that the person can understand and solve. The message is shown as it is."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status

    def __reduce__(self):  # it also comes back from another process
        return ToolError, (self.message, self.status)
