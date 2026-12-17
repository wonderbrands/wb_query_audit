# -*- coding: utf-8 -*-
from datetime import datetime, timedelta, timezone
import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .audit_engine import flush_api_buffer, _get_int_param

_logger = logging.getLogger(__name__)


class QueryAuditLog(models.Model):
    _name = 'query.audit.log'
    _description = 'Registro de Auditoría de Consultas y Exportaciones'
    _order = 'event_date desc, id desc'

    event_date = fields.Datetime(string='Fecha (UTC)', required=True, index=True, readonly=True)
    user_id = fields.Many2one('res.users', string='Usuario', index=True, readonly=True, ondelete='set null')
    session_identifier = fields.Char(string='Sesión (Prefijo)', readonly=True)
    ip_address = fields.Char(string='IP Origen', index=True, readonly=True)
    user_agent = fields.Char(string='User-Agent', readonly=True)
    channel = fields.Selection(
        [
            ('screen', 'Pantalla'),
            ('export_xlsx', 'Exportación Excel'),
            ('export_csv', 'Exportación CSV'),
            ('xmlrpc', 'API XML-RPC'),
            ('jsonrpc', 'API JSON-RPC'),
        ],
        string='Canal',
        required=True,
        index=True,
        readonly=True,
    )
    model_name = fields.Char(string='Modelo', required=True, index=True, readonly=True)
    method = fields.Char(string='Método', required=True, readonly=True)
    domain = fields.Text(string='Filtro (Domain)', readonly=True)
    sort_order = fields.Char(string='Orden', readonly=True)
    group_by = fields.Char(string='Agrupación', readonly=True)
    field_names = fields.Text(string='Campos Solicitados', readonly=True)
    limit = fields.Integer(string='Límite', readonly=True)
    offset = fields.Integer(string='Offset', readonly=True)
    total_count = fields.Integer(string='Total Encontrados', readonly=True)
    returned_count = fields.Integer(string='Entregados', readonly=True)
    record_ids = fields.Json(string='IDs Entregados', readonly=True)
    has_amount = fields.Boolean(string='Incluye Montos', default=False, index=True, readonly=True)
    call_count = fields.Integer(string='Llamadas Agrupadas', default=1, readonly=True)
    alert_level = fields.Selection(
        [
            ('none', 'Ninguna'),
            ('medium', 'Media'),
            ('high', 'Alta'),
        ],
        string='Nivel de Alerta',
        default='none',
        index=True,
        readonly=True,
    )
    exported_externally = fields.Boolean(
        string='Copiado Fuera (Kafka/Backup)',
        default=False,
        index=True,
        readonly=True,
    )
    is_whitelisted = fields.Boolean(
        string='Whitelist',
        compute='_compute_is_whitelisted',
        search='_search_is_whitelisted',
    )

    def _compute_is_whitelisted(self):
        wl_ids = set(self.env['query.audit.whitelist']._get_whitelisted_user_ids())
        for rec in self:
            rec.is_whitelisted = bool(rec.user_id and rec.user_id.id in wl_ids)

    @api.model
    def _search_is_whitelisted(self, operator, value):
        wl_ids = self.env['query.audit.whitelist']._get_whitelisted_user_ids()
        if (operator == '=' and value) or (operator == '!=' and not value):
            return [('user_id', 'in', wl_ids)] if wl_ids else [('id', '=', 0)]
        return ['|', ('user_id', '=', False), ('user_id', 'not in', wl_ids)] if wl_ids else []

    def init(self):
        super().init()
        try:
            self.env.cr.execute("""
                CREATE INDEX IF NOT EXISTS query_audit_log_record_ids_gin
                ON query_audit_log USING gin ((record_ids::jsonb) jsonb_path_ops)
            """)
        except Exception:
            _logger.warning("No se pudo crear índice GIN en query_audit_log.record_ids", exc_info=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('allow_query_audit_create'):
            raise AccessError(_("Los registros de auditoría solo pueden crearse desde el motor de auditoría."))
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('allow_query_audit_internal_write') and set(vals.keys()) <= {'exported_externally'}:
            return super().write(vals)
        raise AccessError(_("Los registros de auditoría son inmutables y no pueden modificarse."))

    def unlink(self):
        if self.env.context.get('allow_query_audit_retention_cleanup'):
            return super().unlink()
        raise AccessError(_("Los registros de auditoría no pueden eliminarse."))

    @api.model
    def _cron_flush_api_buffer(self):
        flushed = flush_api_buffer(self.env, force_all=True)
        if flushed:
            _logger.info("wb_query_audit: cron flush_api_buffer persistió %s registros", flushed)

    @api.model
    def _cron_cleanup_old_logs(self):
        retention_days = max(30, _get_int_param(self.env, 'wb_query_audit.retention_days', 180))
        cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).strftime('%Y-%m-%d %H:%M:%S')
        old_logs = self.sudo().search([
            ('event_date', '<', cutoff),
            ('exported_externally', '=', True),
        ], limit=5000)
        if old_logs:
            count = len(old_logs)
            old_logs.with_context(allow_query_audit_retention_cleanup=True).unlink()
            _logger.info("wb_query_audit: depurados %s registros copiados anteriores a %s", count, cutoff)
