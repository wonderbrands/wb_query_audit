# -*- coding: utf-8 -*-
import functools
import logging

import odoo.service.model as odoo_service_model
from odoo.http import request

from . import models
from . import controllers
from . import wizards
from .models.audit_engine import READ_METHODS, audit_api_call

_logger = logging.getLogger(__name__)


def post_load_hook():
    """
    Envuelve odoo.service.model.execute_cr de forma idempotente para auditar
    llamadas XML-RPC / JSON-RPC sobre modelos configurados cuando existe petición HTTP.
    """
    if getattr(odoo_service_model.execute_cr, '_wb_query_audit_wrapped', False):
        return

    original_execute_cr = odoo_service_model.execute_cr

    @functools.wraps(original_execute_cr)
    def audited_execute_cr(cr, uid, obj, method, *args, **kw):
        result = original_execute_cr(cr, uid, obj, method, *args, **kw)
        if method in READ_METHODS:
            try:
                has_http_request = False
                if request:
                    try:
                        _ = request.httprequest
                        has_http_request = True
                    except RuntimeError:
                        has_http_request = False
                if has_http_request:
                    audit_api_call(cr, uid, obj, method, args, kw, result)
            except Exception:
                _logger.exception("Error inesperado en hook de auditoría execute_cr")
        return result

    audited_execute_cr._wb_query_audit_wrapped = True
    odoo_service_model.execute_cr = audited_execute_cr
    _logger.info("wb_query_audit: post_load_hook aplicado sobre odoo.service.model.execute_cr")
