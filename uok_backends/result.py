class ActivationResult:
    def __init__(self, ok, message="", details="", rolled_back=False):
        self.ok = ok
        self.message = message
        self.details = details
        self.rolled_back = rolled_back

    def __bool__(self):
        return self.ok

    @classmethod
    def ok_result(cls, message=""):
        return cls(True, message=message)

    @classmethod
    def fail(cls, message, details="", rolled_back=False):
        return cls(False, message=message, details=details, rolled_back=rolled_back)