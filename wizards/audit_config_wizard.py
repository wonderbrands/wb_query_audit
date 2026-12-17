# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

from ..models.audit_engine import _get_bool_param, _get_int_param, _get_param


class QueryAuditConfigWizard(models.TransientModel):
    _name = 'query.audit.config.wizard'
    _description = 'Configuración de Auditoría'

    audit_enabled = fields.Boolean(string='Auditoría Activa (Switch Universal)')
    pg_store_screen = fields.Boolean(string='Guardar Pantalla en PostgreSQL')
    pg_store_api = fields.Boolean(string='Guardar API en PostgreSQL')
    kafka_enabled = fields.Boolean(string='Publicar en Kafka')
    kafka_topic = fields.Char(string='Tópico Kafka')
    alert_export_min_records = fields.Integer(string='Umbral Alerta Alta Exportación (registros)')
    alert_api_single_row_threshold = fields.Integer(string='Umbral Fila Propia API (registros)')
    alert_pagination_streak = fields.Integer(string='Umbral Alerta Media Paginación (páginas)')
    retention_days = fields.Integer(string='Días de Retención')

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        env = self.env
        defaults = {
            'audit_enabled': _get_bool_param(env, 'wb_query_audit.enabled', default=True),
            'pg_store_screen': _get_bool_param(env, 'wb_query_audit.pg_store_screen', default=True),
            'pg_store_api': _get_bool_param(env, 'wb_query_audit.pg_store_api', default=True),
            'kafka_enabled': _get_bool_param(env, 'wb_query_audit.kafka_enabled', default=True),
            'kafka_topic': _get_param(env, 'wb_query_audit.kafka_topic', default='odoo.query.audit') or 'odoo.query.audit',
            'alert_export_min_records': _get_int_param(env, 'wb_query_audit.alert_export_min_records', 200),
            'alert_api_single_row_threshold': _get_int_param(env, 'wb_query_audit.alert_api_single_row_threshold', 200),
            'alert_pagination_streak': _get_int_param(env, 'wb_query_audit.alert_pagination_streak', 10),
            'retention_days': _get_int_param(env, 'wb_query_audit.retention_days', 180),
        }
        for key, val in defaults.items():
            if key in fields_list or not fields_list:
                res[key] = val
        return res

    def action_save(self):
        self.ensure_one()
        icp = self.env['ir.config_parameter'].sudo()
        icp.set_param('wb_query_audit.enabled', 'True' if self.audit_enabled else 'False')
        icp.set_param('wb_query_audit.pg_store_screen', 'True' if self.pg_store_screen else 'False')
        icp.set_param('wb_query_audit.pg_store_api', 'True' if self.pg_store_api else 'False')
        icp.set_param('wb_query_audit.kafka_enabled', 'True' if self.kafka_enabled else 'False')
        icp.set_param('wb_query_audit.kafka_topic', (self.kafka_topic or 'odoo.query.audit').strip())
        icp.set_param('wb_query_audit.alert_export_min_records', str(max(1, self.alert_export_min_records)))
        icp.set_param('wb_query_audit.alert_api_single_row_threshold', str(max(1, self.alert_api_single_row_threshold)))
        icp.set_param('wb_query_audit.alert_pagination_streak', str(max(1, self.alert_pagination_streak)))
        icp.set_param('wb_query_audit.retention_days', str(max(1, self.retention_days)))

        self.env.registry.clear_all_caches()
        self.env.registry.signal_changes()

        if self.audit_enabled:
            title = _("Auditoría Activa")
            message = _("Configuración guardada. El motor de auditoría está encendido.")
            notif_type = 'success'
        else:
            title = _("Auditoría Apagada")
            message = _("El módulo ha sido apagado universalmente en todos los canales.")
            notif_type = 'warning'

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': title,
                'message': message,
                'type': notif_type,
                'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
