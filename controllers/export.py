# -*- coding: utf-8 -*-
import json
import logging

from odoo import http
from odoo.http import request
from odoo.addons.web.controllers.export import CSVExport, ExcelExport

from ..models.audit_engine import audit_export, is_model_audited

_logger = logging.getLogger(__name__)


def _audited_export_base(super_base_fn, data, channel):
    try:
        params = json.loads(data) if data else {}
    except Exception:
        return super_base_fn(data)

    if not is_model_audited(request.env, params.get('model'), scope='export'):
        return super_base_fn(data)

    request.audit_export_ids = []
    try:
        response = super_base_fn(data)
        audit_export(request.env, channel, params, list(request.audit_export_ids))
        return response
    finally:
        request.audit_export_ids = None


class AuditExcelExport(ExcelExport):

    def base(self, data):
        return _audited_export_base(super().base, data, 'export_xlsx')


class AuditCSVExport(CSVExport):

    def base(self, data):
        return _audited_export_base(super().base, data, 'export_csv')


try:
    from odoo.addons.wmds.controllers.order_channel import OrderChannelController

    class AuditWmdsOrderChannel(OrderChannelController):

        @http.route(
            '/wmds/v2/engine/export_order_channel_excel',
            type='json',
            auth='user',
            methods=['POST'],
            csrf=False,
        )
        def export_order_channel_excel(self, **kw):
            response = super().export_order_channel_excel(**kw)
            try:
                params = {
                    'model': 'sale.order',
                    'domain': kw,
                    'fields': [{'name': 'name'}, {'name': 'amount_total'}],
                }
                audit_export(request.env, 'export_xlsx', params, [], method='export_order_channel_excel')
            except Exception:
                _logger.exception("Error auditando export_order_channel_excel")
            return response
except ImportError:
    pass
