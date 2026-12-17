# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request
from odoo.addons.web.controllers.dataset import DataSet

from ..models.audit_engine import READ_METHODS, audit_call, is_model_audited


class AuditDataSet(DataSet):

    @http.route(['/web/dataset/call_kw', '/web/dataset/call_kw/<path:path>'], type='json', auth='user', readonly=DataSet._call_kw_readonly)
    def call_kw(self, model, method, args, kwargs, path=None):
        result = super().call_kw(model, method, args, kwargs, path=path)
        if method in READ_METHODS and is_model_audited(request.env, model, scope='screen'):
            audit_call(request.env, 'screen', model, method, args, kwargs, result)
        return result
