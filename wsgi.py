"""Point d'entrée WSGI / serveur de dev.

  Dev   : python wsgi.py            (serveur Flask intégré, port 5000)
  Prod  : gunicorn 'wsgi:app'       (app exposée au niveau module)
"""

from billing.api.app import create_app

app = create_app(start_worker=True)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
