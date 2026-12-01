import os

from flask import Flask


def create_app(test_config=None):
    """应用工厂：创建 Flask 应用、初始化数据库并注册路由。"""
    app = Flask(__name__)
    basedir = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
    app.config.from_mapping(
        SECRET_KEY=os.environ.get('SECRET_KEY', 'dev-only-secret-key'),
        DATABASE=os.environ.get(
            'DATABASE_PATH', os.path.join(basedir, 'data', 'app.db')),
        SAMPLE_DATA_DIR=os.environ.get(
            'SAMPLE_DATA_DIR', os.path.join(basedir, 'sample_data')),
    )
    if test_config:
        app.config.update(test_config)

    from . import db
    db.init_app(app)

    from . import routes
    app.register_blueprint(routes.bp)

    return app
