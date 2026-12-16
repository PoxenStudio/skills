class ParamsError(Exception):
    """命令行参数不合法。"""


class SkillError(Exception):
    def __init__(self, message, code="translate.failed"):
        super().__init__(message)
        self.code = code
