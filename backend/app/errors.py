"""统一业务异常。路由里 raise ApiError(...)，main.py 统一转成 {"code","message","detail"}。"""


class ApiError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.detail = detail or {}

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "detail": self.detail}
