class ParamsError(Exception):
    """命令行参数不合法。"""


class CreatorError(Exception):
    def __init__(self, message, code="epub.failed"):
        super().__init__(message)
        self.code = code
