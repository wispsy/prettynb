<table>
  <tr>
    <td valign="middle">
      <img src="https://raw.githubusercontent.com/wispsy/prettynb/main/apps/web/docs/assets/prettynb-web-avatar.png" width="75" alt="prettynb-web mark" />
    </td>
    <td valign="middle">
      <h1>prettynb-web</h1>
      <a href="https://github.com/wispsy/prettynb/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/CI%20%F0%9F%8D%91-private-blue" alt="CI 🍑 | private" /></a>
      <a href="https://pypi.org/project/prettynb-web/"><img src="https://img.shields.io/pypi/v/prettynb-web" alt="pypi | version" /></a>
      <a href="#quickstart"><img src="https://img.shields.io/badge/python-3.14%2B-blue" alt="python | 3.14+" /></a>
    </td>
  </tr>
</table>

## Quickstart

```sh
python -m pip install prettynb-web
```

In a compatible [Evok](https://github.com/wispsy/evok) project, run
`ev add prettynb-web` followed by `ev install`.

Install with `python -m pip install prettynb-web` or
`python -m pip install 'prettynb[web]'`. Both install this publisher and
a compatible Pretty Notebook client.

Configure a private state directory and deployment environment before running
`prettynb-web --workers 4 --port 8000`. The listener binds to loopback. See the
[deployment guide](https://github.com/wispsy/prettynb/blob/main/docs/web.md)
for environment settings, the supported reverse proxy, and backup and restore.
