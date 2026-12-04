# Pretty Notebook web publisher

Install with `python -m pip install prettynb-web` or
`python -m pip install 'prettynb[web]'`. Both install this publisher and
a compatible Pretty Notebook client.

Configure a private state directory and deployment environment before running
`prettynb-web --workers 4 --port 8000`. The listener binds to loopback. See the
[deployment guide](https://github.com/wispsy/prettynb/blob/main/docs/web.md)
for environment settings, the supported reverse proxy, and backup and restore.
