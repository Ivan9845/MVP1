# Объявляет ошибки доступа, поиска и проверки данных без привязки к HTTP.
class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class InvalidInput(Exception):
    pass


class UploadTooLarge(Exception):
    pass


class PermissionDenied(Exception):
    pass
