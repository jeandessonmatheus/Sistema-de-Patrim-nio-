from flask import abort, jsonify
from flask_login import current_user, login_required
from sqlalchemy import text


def register_ops_routes(app, *, db, request_metrics, utcnow):
    @app.route('/healthz')
    def healthz():
        """Healthcheck operacional para monitoração externa."""
        db_ok = True
        try:
            db.session.execute(text('SELECT 1'))
        except Exception:
            db_ok = False
        status = 200 if db_ok else 503
        return jsonify({
            'status': 'ok' if db_ok else 'degraded',
            'service': 'planet_patrimonio',
            'time': utcnow().isoformat(),
            'db_ok': db_ok
        }), status

    @app.route('/ops/metrics')
    @login_required
    def ops_metrics():
        """Métricas básicas em JSON para operação."""
        if not (current_user.has_role('super_admin') or current_user.has_role('admin')):
            abort(403)
        snapshot = request_metrics.snapshot()
        return jsonify({
            'status': 'ok',
            'metrics': snapshot,
            'generated_at': utcnow().isoformat()
        })
