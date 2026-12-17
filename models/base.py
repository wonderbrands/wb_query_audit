# -*- coding: utf-8 -*-
from odoo import models
from odoo.http import request

from .audit_engine import is_model_audited


class Base(models.AbstractModel):
    _inherit = 'base'

    def export_data(self, fields_to_export):
        result = super().export_data(fields_to_export)
        if request and is_model_audited(self.env, self._name, scope='export'):
            ids_bucket = getattr(request, 'audit_export_ids', None)
            if ids_bucket is not None:
                ids_bucket.extend(self.ids)
        return result
