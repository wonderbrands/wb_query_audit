# -*- coding: utf-8 -*-
from odoo import api, fields, models, tools


class QueryAuditModel(models.Model):
    _name = 'query.audit.model'
    _description = 'Modelos Auditados'
    _rec_name = 'model_id'
    _order = 'model_name asc'

    model_id = fields.Many2one(
        'ir.model',
        string='Modelo',
        required=True,
        ondelete='cascade',
        domain=[('transient', '=', False)],
    )
    model_name = fields.Char(
        related='model_id.model',
        string='Nombre Técnico',
        store=True,
        readonly=True,
        index=True,
    )
    active = fields.Boolean(
        string='Activo',
        default=True,
        help='Switch principal para encender o apagar la auditoría sobre este modelo.',
    )
    audit_screen = fields.Boolean(
        string='Pantalla',
        default=True,
        help='Auditar listas, fichas y agrupaciones en interfaz web.',
    )
    audit_export = fields.Boolean(
        string='Exportaciones',
        default=True,
        help='Auditar descargas a Excel y CSV.',
    )
    audit_api = fields.Boolean(
        string='API (XML/JSON-RPC)',
        default=True,
        help='Auditar consultas por XML-RPC y JSON-RPC.',
    )

    _sql_constraints = [
        ('model_id_uniq', 'unique(model_id)', 'Este modelo ya está configurado en Auditoría de Consultas.'),
    ]

    @tools.ormcache()
    def _get_audited_models_map(self):
        """Mapa cacheado en memoria de modelos activos para evitar queries en cada lectura."""
        records = self.sudo().search([('active', '=', True)])
        return {
            rec.model_name: {
                'screen': bool(rec.audit_screen),
                'export': bool(rec.audit_export),
                'api': bool(rec.audit_api),
            }
            for rec in records
            if rec.model_name
        }

    def _clear_audit_models_cache(self):
        if hasattr(self.env.registry, 'clear_cache'):
            self.env.registry.clear_cache()
        else:
            self._get_audited_models_map.clear_cache(self)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self._clear_audit_models_cache()
        return records

    def write(self, vals):
        res = super().write(vals)
        self._clear_audit_models_cache()
        return res

    def unlink(self):
        res = super().unlink()
        self._clear_audit_models_cache()
        return res
