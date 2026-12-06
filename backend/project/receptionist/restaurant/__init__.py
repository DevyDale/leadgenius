"""Restaurant operations services (Phase 6, docs/RESTAURANT_OPERATIONS.md).
The website, Flutter and the AI tools all call these; none of them
implements availability, pricing, allocation or state rules itself."""


class RestaurantError(Exception):
    def __init__(self, message, code='invalid', status=400, fields=None, data=None):
        super().__init__(message)
        self.message, self.code, self.status, self.fields, self.data = message, code, status, fields or {}, data or {}
