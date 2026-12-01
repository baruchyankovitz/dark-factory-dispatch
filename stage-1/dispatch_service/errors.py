class ApiError(Exception):
    def __init__(self, status, code, message=""):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message or code


def validation(message="invalid request"):
    return ApiError(422, "validation_failed", message)
