class ModelError(RuntimeError):
    """对外只提供脱敏后的模型错误。"""


class TransientModelError(ModelError):
    def __init__(self, message="模型暂时不可用", retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class ResponseError(ValueError):
    """模型响应无法用于下一步决策。"""


class ToolError(ValueError):
    """可安全反馈给模型的工具错误。"""


class Limit(Exception):
    """执行预算耗尽。"""


class MissingResource(LookupError):
    pass


class QueueFull(OverflowError):
    pass


class KeyConflict(ValueError):
    pass
