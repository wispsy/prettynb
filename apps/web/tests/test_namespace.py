"""Namespace boundaries reject legacy application configuration and headers."""

from prettynb_web import web_config


def test_legacy_host_variable_does_not_configure_web(monkeypatch):
    monkeypatch.delenv('PRETTYNB_ALLOWED_HOSTS', raising=False)
    monkeypatch.setenv('PNBP_ALLOWED_HOSTS', 'legacy.example')
    assert 'legacy.example' not in web_config.allowed_hosts()
    monkeypatch.setenv('PRETTYNB_ALLOWED_HOSTS', 'notes.example')
    assert web_config.allowed_hosts() == ['notes.example']


def test_bootstrap_requires_the_prettynb_header(client, root_credentials, bootstrap_headers):
    token = bootstrap_headers['X-PRETTYNB-Bootstrap-Token']
    refused = client.post('/api/users', json=root_credentials, headers={'X-PNBP-Bootstrap-Token': token})
    assert refused.status_code == 403
    created = client.post('/api/users', json=root_credentials, headers=bootstrap_headers)
    assert created.status_code == 200
