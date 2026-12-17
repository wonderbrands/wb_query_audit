# -*- coding: utf-8 -*-
from datetime import datetime, timezone
import json
import logging
import threading
import time

import odoo
from odoo.http import request

_logger = logging.getLogger(__name__)

AUDITED_MODELS = frozenset({
    'sale.order',
    'sale.order.line',
    'account.move',
    'account.move.line',
})

READ_METHODS = frozenset({
    'web_search_read',
    'search_read',
    'web_read',
    'read',
    'search',
    'web_read_group',
    'read_group',
})

AMOUNT_KEYWORDS = ('amount', 'price', 'total', 'subtotal', 'balance', 'debit', 'credit')
DOC_KEYWORDS = ('name', 'ref', 'invoice_origin', 'channel_order', 'display_name')
CHANNEL_KEYWORDS = ('team_id', 'channel')
INVOICE_STATE_KEYWORDS = ('invoice_status', 'state', 'payment_state')

_API_BUFFER_LOCK = threading.Lock()
# key: (db_name, uid, ip, model_name, method, hour_str)
_API_BUFFER = {}

_PAGINATION_LOCK = threading.Lock()
# key: (db_name, uid, model_name) -> {'last_offset': int, 'streak': int, 'ts': float}
_PAGINATION_STATE = {}
_PAGINATION_TTL_SECONDS = 900.0

_RPC_CONTEXT = threading.local()


def _get_param(env, key, default=''):
    return env['ir.config_parameter'].sudo().get_param(key, default=default)


def _get_bool_param(env, key, default=True):
    raw = _get_param(env, key, default='True' if default else 'False')
    return str(raw).strip().lower() in ('1', 'true', 'yes', 'on')


def _get_int_param(env, key, default=0):
    try:
        return int(_get_param(env, key, default=str(default)) or default)
    except (TypeError, ValueError):
        return default


def is_audit_enabled(env):
    try:
        return _get_bool_param(env, 'wb_query_audit.enabled', default=True)
    except Exception:
        return False


def is_model_audited(env, model_name, scope='screen'):
    """Verifica contra query.audit.model (cacheado en ORM) si el modelo y canal están activos."""
    if not model_name:
        return False
    try:
        if 'query.audit.model' in env:
            models_map = env['query.audit.model'].sudo()._get_audited_models_map()
            cfg = models_map.get(model_name)
            return bool(cfg and cfg.get(scope, True))
    except Exception:
        _logger.debug("wb_query_audit: fallback a AUDITED_MODELS para %s", model_name, exc_info=True)
    return model_name in AUDITED_MODELS


def get_client_ip():
    if getattr(_RPC_CONTEXT, 'active', False):
        return getattr(_RPC_CONTEXT, 'ip', '') or ''
    if not request:
        return ''
    try:
        fwd = request.httprequest.headers.get('X-Forwarded-For') or ''
        if fwd:
            return fwd.split(',')[0].strip()
        return request.httprequest.remote_addr or ''
    except Exception:
        return ''


def get_user_agent():
    if getattr(_RPC_CONTEXT, 'active', False):
        return getattr(_RPC_CONTEXT, 'ua', '') or ''
    if not request:
        return ''
    try:
        ua = request.httprequest.headers.get('User-Agent') or ''
        return ua[:256]
    except Exception:
        return ''


def get_session_prefix(channel):
    if channel in ('xmlrpc', 'jsonrpc') or not request:
        return ''
    try:
        sid = getattr(request.session, 'sid', '') or ''
        return sid[:16]
    except Exception:
        return ''


def _detect_api_channel():
    if getattr(_RPC_CONTEXT, 'active', False):
        return getattr(_RPC_CONTEXT, 'channel', 'xmlrpc') or 'xmlrpc'
    if not request:
        return 'xmlrpc'
    try:
        path = request.httprequest.path or ''
        if 'jsonrpc' in path:
            return 'jsonrpc'
    except Exception:
        pass
    return 'xmlrpc'


def _safe_json_str(value, max_len=16000):
    if value is None:
        return ''
    try:
        text = json.dumps(value, default=str, ensure_ascii=False)
    except Exception:
        text = str(value)
    return text[:max_len]


def _extract_call_params(method, args, kwargs):
    args = args or ()
    kwargs = kwargs or {}
    domain = kwargs.get('domain')
    fields_list = kwargs.get('fields')
    specification = kwargs.get('specification')
    sort_order = kwargs.get('order') or kwargs.get('orderby') or ''
    group_by = kwargs.get('groupby') or ''
    limit = kwargs.get('limit') or 0
    offset = kwargs.get('offset') or 0

    if method in ('search_read', 'web_search_read', 'search'):
        if domain is None and len(args) >= 1 and isinstance(args[0], (list, tuple)):
            domain = args[0]
        if method in ('search_read', 'web_search_read'):
            if fields_list is None and len(args) >= 2 and isinstance(args[1], (list, tuple)):
                fields_list = args[1]
            if not offset and len(args) >= 3 and isinstance(args[2], int):
                offset = args[2]
            if not limit and len(args) >= 4 and isinstance(args[3], int):
                limit = args[3]
            if not sort_order and len(args) >= 5 and isinstance(args[4], str):
                sort_order = args[4]
        else:
            if not offset and len(args) >= 2 and isinstance(args[1], int):
                offset = args[1]
            if not limit and len(args) >= 3 and isinstance(args[2], int):
                limit = args[2]
            if not sort_order and len(args) >= 4 and isinstance(args[3], str):
                sort_order = args[3]
    elif method in ('read', 'web_read'):
        if len(args) >= 1 and isinstance(args[0], (list, tuple)):
            domain = [('id', 'in', list(args[0]))]
        if fields_list is None and len(args) >= 2 and isinstance(args[1], (list, tuple)):
            fields_list = args[1]
    elif method in ('read_group', 'web_read_group'):
        if domain is None and len(args) >= 1 and isinstance(args[0], (list, tuple)):
            domain = args[0]
        if fields_list is None and len(args) >= 2 and isinstance(args[1], (list, tuple)):
            fields_list = args[1]
        if not group_by and len(args) >= 3:
            group_by = args[2]

    if not fields_list and isinstance(specification, dict):
        fields_list = list(specification.keys())

    if isinstance(group_by, (list, tuple)):
        group_by = ','.join(str(g) for g in group_by)

    return {
        'domain': _safe_json_str(domain or []),
        'field_names': _safe_json_str(list(fields_list or [])),
        'fields_raw': [str(f) for f in (fields_list or [])],
        'sort_order': str(sort_order or ''),
        'group_by': str(group_by or ''),
        'limit': int(limit or 0),
        'offset': int(offset or 0),
    }


def extract_ids_and_counts(method, result):
    """Extrae únicamente IDs enteros y conteos sin almacenar valores de negocio ni PII."""
    ids = []
    total_count = 0

    if isinstance(result, dict):
        total_count = int(result.get('length') or 0)
        records = result.get('records')
        if isinstance(records, list):
            for rec in records:
                if isinstance(rec, dict) and isinstance(rec.get('id'), int):
                    ids.append(rec['id'])
        elif isinstance(result.get('groups'), list):
            for grp in result['groups']:
                if isinstance(grp, dict) and isinstance(grp.get('__records'), list):
                    for rec in grp['__records']:
                        if isinstance(rec, dict) and isinstance(rec.get('id'), int):
                            ids.append(rec['id'])
    elif isinstance(result, list):
        if method == 'search':
            ids = [x for x in result if isinstance(x, int)]
        else:
            for item in result:
                if isinstance(item, dict) and isinstance(item.get('id'), int):
                    ids.append(item['id'])
        total_count = len(ids)
    elif isinstance(result, int):
        total_count = result

    returned_count = len(ids)
    if not total_count:
        total_count = returned_count
    return ids, total_count, returned_count


def detect_has_amount(field_names_str, sort_order=''):
    haystack = f"{field_names_str or ''} {sort_order or ''}".lower()
    return any(kw in haystack for kw in AMOUNT_KEYWORDS)


def _detect_has_doc(field_names_str):
    haystack = (field_names_str or '').lower()
    return any(kw in haystack for kw in DOC_KEYWORDS)


def _track_pagination_streak(db_name, uid, model_name, offset, limit):
    if not uid or limit <= 0:
        return 1
    now = time.monotonic()
    key = (db_name, uid, model_name)
    with _PAGINATION_LOCK:
        prev = _PAGINATION_STATE.get(key)
        if prev and (now - prev['ts']) <= _PAGINATION_TTL_SECONDS and offset > prev['last_offset']:
            streak = prev['streak'] + 1
        else:
            streak = 1
        _PAGINATION_STATE[key] = {'last_offset': offset, 'streak': streak, 'ts': now}
        return streak


def evaluate_alert_level(env, channel, model_name, field_names_str, domain_str, sort_order, returned_count, has_amount, uid, offset=0, limit=0):
    min_export = _get_int_param(env, 'wb_query_audit.alert_export_min_records', 200)
    max_streak = _get_int_param(env, 'wb_query_audit.alert_pagination_streak', 10)

    if channel in ('export_xlsx', 'export_csv'):
        if returned_count > min_export and has_amount and _detect_has_doc(field_names_str):
            return 'high'

    dom_low = (domain_str or '').lower()
    sort_low = (sort_order or '').lower()
    filters_channel = any(kw in dom_low for kw in CHANNEL_KEYWORDS)
    filters_inv_state = any(kw in dom_low for kw in INVOICE_STATE_KEYWORDS)
    sorts_amount = any(kw in sort_low for kw in AMOUNT_KEYWORDS)
    if filters_channel and filters_inv_state and sorts_amount:
        return 'high'

    if channel == 'screen' and offset > 0:
        streak = _track_pagination_streak(env.cr.dbname, uid, model_name, offset, limit or 80)
        if streak > max_streak:
            return 'medium'

    return 'none'


def publish_to_kafka(env, payload):
    """Publicación asíncrona no bloqueante en Kafka cuando wb_data_kafka_producer_engine está disponible."""
    try:
        if not _get_bool_param(env, 'wb_query_audit.kafka_enabled', default=True):
            return False
        if 'kafka.message.handler' not in env:
            return False
        Handler = env['kafka.message.handler'].sudo()
        if Handler._is_circuit_open():
            return False
        producer = Handler._get_producer()
        if not producer:
            return False
        topic = _get_param(env, 'wb_query_audit.kafka_topic', default='odoo.query.audit') or 'odoo.query.audit'
        data_bytes = json.dumps(payload, default=str, ensure_ascii=False).encode('utf-8')
        producer.produce(topic, value=data_bytes)
        producer.poll(0)
        return True
    except Exception:
        _logger.debug("wb_query_audit: Kafka omitido/no disponible para evento", exc_info=True)
        return False


def write_pg_log(env, vals):
    """Persiste una fila en query.audit.log usando un cursor independiente."""
    try:
        with env.registry.cursor() as cr:
            audit_env = odoo.api.Environment(cr, odoo.SUPERUSER_ID, {'allow_query_audit_create': True})
            audit_env['query.audit.log'].create(vals)
            cr.commit()
    except Exception:
        _logger.exception("wb_query_audit: No se pudo guardar la auditoría en PostgreSQL")


def _emit_audit_record(env, vals, force_pg=False):
    kafka_sent = publish_to_kafka(env, vals)
    if kafka_sent:
        vals = dict(vals, exported_externally=True)

    channel = vals.get('channel')
    alert_level = vals.get('alert_level', 'none')
    should_store_pg = (
        force_pg
        or channel in ('export_xlsx', 'export_csv')
        or alert_level in ('medium', 'high')
        or (channel == 'screen' and _get_bool_param(env, 'wb_query_audit.pg_store_screen', default=True))
        or (channel in ('xmlrpc', 'jsonrpc') and _get_bool_param(env, 'wb_query_audit.pg_store_api', default=True))
    )
    if should_store_pg:
        write_pg_log(env, vals)


def audit_call(env, channel, model_name, method, args, kwargs, result):
    if not is_audit_enabled(env):
        return
    try:
        parsed = _extract_call_params(method, args, kwargs)
        ids, total_count, returned_count = extract_ids_and_counts(method, result)
        has_amount = detect_has_amount(parsed['field_names'], parsed['sort_order'])
        uid = env.uid
        alert_level = evaluate_alert_level(
            env=env,
            channel=channel,
            model_name=model_name,
            field_names_str=parsed['field_names'],
            domain_str=parsed['domain'],
            sort_order=parsed['sort_order'],
            returned_count=returned_count,
            has_amount=has_amount,
            uid=uid,
            offset=parsed['offset'],
            limit=parsed['limit'],
        )
        vals = {
            'event_date': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
            'user_id': uid,
            'session_identifier': get_session_prefix(channel),
            'ip_address': get_client_ip(),
            'user_agent': get_user_agent(),
            'channel': channel,
            'model_name': model_name,
            'method': method,
            'domain': parsed['domain'],
            'sort_order': parsed['sort_order'],
            'group_by': parsed['group_by'],
            'field_names': parsed['field_names'],
            'limit': parsed['limit'],
            'offset': parsed['offset'],
            'total_count': total_count,
            'returned_count': returned_count,
            'record_ids': ids,
            'has_amount': has_amount,
            'call_count': 1,
            'alert_level': alert_level,
        }
        _emit_audit_record(env, vals)
    except Exception:
        _logger.exception("wb_query_audit: fallo en audit_call")


def audit_export(env, channel, params, export_ids, method='export_data'):
    if not is_audit_enabled(env):
        return
    try:
        model_name = params.get('model') or ''
        fields_raw = params.get('fields') or []
        field_names = [f.get('name') if isinstance(f, dict) else str(f) for f in fields_raw]
        field_names_str = _safe_json_str(field_names)
        domain_str = _safe_json_str(params.get('domain') or [])
        groupby = params.get('groupby') or ''
        if isinstance(groupby, (list, tuple)):
            groupby = ','.join(str(g) for g in groupby)

        unique_ids = list(dict.fromkeys(int(i) for i in (export_ids or []) if isinstance(i, int)))
        returned_count = len(unique_ids)
        has_amount = detect_has_amount(field_names_str, '')
        alert_level = evaluate_alert_level(
            env=env,
            channel=channel,
            model_name=model_name,
            field_names_str=field_names_str,
            domain_str=domain_str,
            sort_order='',
            returned_count=returned_count,
            has_amount=has_amount,
            uid=env.uid,
        )
        vals = {
            'event_date': datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'),
            'user_id': env.uid,
            'session_identifier': get_session_prefix(channel),
            'ip_address': get_client_ip(),
            'user_agent': get_user_agent(),
            'channel': channel,
            'model_name': model_name,
            'method': method,
            'domain': domain_str,
            'sort_order': '',
            'group_by': str(groupby or ''),
            'field_names': field_names_str,
            'limit': 0,
            'offset': 0,
            'total_count': returned_count,
            'returned_count': returned_count,
            'record_ids': unique_ids,
            'has_amount': has_amount,
            'call_count': 1,
            'alert_level': alert_level,
        }
        _emit_audit_record(env, vals, force_pg=True)
    except Exception:
        _logger.exception("wb_query_audit: fallo en audit_export")


def flush_api_buffer(env, force_all=False):
    """Vacía entradas acumuladas del buffer de API en memoria hacia Kafka / PostgreSQL."""
    now = time.monotonic()
    to_flush = []
    with _API_BUFFER_LOCK:
        for key in list(_API_BUFFER.keys()):
            if key[0] != env.cr.dbname:
                continue
            entry = _API_BUFFER[key]
            if force_all or (now - entry['first_ts']) >= 60.0 or entry['vals']['call_count'] >= 50:
                to_flush.append(_API_BUFFER.pop(key)['vals'])

    for vals in to_flush:
        _emit_audit_record(env, vals)
    return len(to_flush)


def audit_api_call(cr, uid, model_name, method, args, kw, result):
    """Registra llamadas XML-RPC/JSON-RPC: fila propia si >200 registros o alerta, resumida por hora si es pequeña."""
    try:
        env = odoo.api.Environment(cr, uid, {})
        if not is_audit_enabled(env) or not is_model_audited(env, model_name, scope='api'):
            return

        channel = _detect_api_channel()
        parsed = _extract_call_params(method, args, kw)
        ids, total_count, returned_count = extract_ids_and_counts(method, result)
        has_amount = detect_has_amount(parsed['field_names'], parsed['sort_order'])
        single_threshold = _get_int_param(env, 'wb_query_audit.alert_api_single_row_threshold', 200)
        alert_level = evaluate_alert_level(
            env=env,
            channel=channel,
            model_name=model_name,
            field_names_str=parsed['field_names'],
            domain_str=parsed['domain'],
            sort_order=parsed['sort_order'],
            returned_count=returned_count,
            has_amount=has_amount,
            uid=uid,
            offset=parsed['offset'],
            limit=parsed['limit'],
        )
        now_utc = datetime.now(timezone.utc)
        ip = get_client_ip()
        ua = get_user_agent()

        if returned_count > single_threshold or alert_level != 'none':
            vals = {
                'event_date': now_utc.strftime('%Y-%m-%d %H:%M:%S'),
                'user_id': uid,
                'session_identifier': '',
                'ip_address': ip,
                'user_agent': ua,
                'channel': channel,
                'model_name': model_name,
                'method': method,
                'domain': parsed['domain'],
                'sort_order': parsed['sort_order'],
                'group_by': parsed['group_by'],
                'field_names': parsed['field_names'],
                'limit': parsed['limit'],
                'offset': parsed['offset'],
                'total_count': total_count,
                'returned_count': returned_count,
                'record_ids': ids,
                'has_amount': has_amount,
                'call_count': 1,
                'alert_level': alert_level,
            }
            _emit_audit_record(env, vals, force_pg=(alert_level != 'none'))
            return

        hour_str = now_utc.strftime('%Y-%m-%d %H')
        buf_key = (cr.dbname, uid, ip, model_name, method, hour_str)
        with _API_BUFFER_LOCK:
            entry = _API_BUFFER.get(buf_key)
            if entry is None:
                _API_BUFFER[buf_key] = {
                    'first_ts': time.monotonic(),
                    'vals': {
                        'event_date': now_utc.strftime('%Y-%m-%d %H:%M:%S'),
                        'user_id': uid,
                        'session_identifier': '',
                        'ip_address': ip,
                        'user_agent': ua,
                        'channel': channel,
                        'model_name': model_name,
                        'method': method,
                        'domain': parsed['domain'],
                        'sort_order': parsed['sort_order'],
                        'group_by': parsed['group_by'],
                        'field_names': parsed['field_names'],
                        'limit': parsed['limit'],
                        'offset': parsed['offset'],
                        'total_count': total_count,
                        'returned_count': returned_count,
                        'record_ids': ids[:200],
                        'has_amount': has_amount,
                        'call_count': 1,
                        'alert_level': 'none',
                    },
                }
            else:
                v = entry['vals']
                v['call_count'] += 1
                v['total_count'] += total_count
                v['returned_count'] += returned_count
                v['has_amount'] = v['has_amount'] or has_amount
                if len(v['record_ids']) < 200 and ids:
                    remaining = 200 - len(v['record_ids'])
                    v['record_ids'].extend(ids[:remaining])

        flush_api_buffer(env, force_all=False)
    except Exception:
        _logger.exception("wb_query_audit: fallo en audit_api_call")


def ensure_execute_cr_wrapped():
    """Envuelve dispatch_rpc y execute_cr de forma idempotente en el worker actual."""
    import functools
    import odoo.http as odoo_http
    import odoo.service.model as odoo_service_model

    if not getattr(odoo_http.dispatch_rpc, '_wb_query_audit_wrapped', False):
        original_dispatch_rpc = odoo_http.dispatch_rpc

        @functools.wraps(original_dispatch_rpc)
        def audited_dispatch_rpc(service_name, method, params):
            if service_name != 'object':
                return original_dispatch_rpc(service_name, method, params)

            ip = ''
            ua = ''
            channel = 'xmlrpc'
            try:
                if request:
                    fwd = request.httprequest.headers.get('X-Forwarded-For') or ''
                    ip = fwd.split(',')[0].strip() if fwd else (request.httprequest.remote_addr or '')
                    ua = (request.httprequest.headers.get('User-Agent') or '')[:256]
                    channel = 'jsonrpc' if 'jsonrpc' in (request.httprequest.path or '') else 'xmlrpc'
            except Exception:
                pass

            _RPC_CONTEXT.active = True
            _RPC_CONTEXT.ip = ip
            _RPC_CONTEXT.ua = ua
            _RPC_CONTEXT.channel = channel
            try:
                return original_dispatch_rpc(service_name, method, params)
            finally:
                _RPC_CONTEXT.active = False
                _RPC_CONTEXT.ip = ''
                _RPC_CONTEXT.ua = ''
                _RPC_CONTEXT.channel = 'xmlrpc'

        audited_dispatch_rpc._wb_query_audit_wrapped = True
        odoo_http.dispatch_rpc = audited_dispatch_rpc
        try:
            import odoo.addons.base.controllers.rpc as odoo_rpc_ctrl
            odoo_rpc_ctrl.dispatch_rpc = audited_dispatch_rpc
        except Exception:
            pass

    if not getattr(odoo_service_model.execute_cr, '_wb_query_audit_wrapped', False):
        original_execute_cr = odoo_service_model.execute_cr

        @functools.wraps(original_execute_cr)
        def audited_execute_cr(cr, uid, obj, method, *args, **kw):
            result = original_execute_cr(cr, uid, obj, method, *args, **kw)
            if method in READ_METHODS and getattr(_RPC_CONTEXT, 'active', False):
                try:
                    audit_api_call(cr, uid, obj, method, args, kw, result)
                except Exception:
                    _logger.exception("Error inesperado en hook de auditoría execute_cr")
            return result

        audited_execute_cr._wb_query_audit_wrapped = True
        odoo_service_model.execute_cr = audited_execute_cr
        _logger.info("wb_query_audit: dispatch_rpc y execute_cr envueltos en worker actual")
