"""Le tabelle di Valuebet vivono solo nel database principale; per tutte le altre app il router non decide nulla
(restituisce None) e tutto resta com'era."""


class SoloPrincipale:
    app = 'valuebet'

    def db_for_read(self, model, **hints):
        return 'default' if model._meta.app_label == self.app else None

    def db_for_write(self, model, **hints):
        return 'default' if model._meta.app_label == self.app else None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label == self.app:
            return db == 'default'
        return None
