# Pretty Notebook 0.16.0

Pretty Notebook requires Python 3.14 or newer. Install the publisher with either
`pip install prettynb-web` or `pip install 'prettynb[web]'`. Both select the
`prettynb-web` 0.2.x distribution for this core release.

- Web input validation now uses Enforce Type throughout. Invalid typed inputs
  still receive HTTP 422 with field locations. The validation codes changed and
  errors omit the submitted values. JSON request objects reject unknown keys.
- Notebook metadata uses the Parse YAML decimal profile. Dates, leading-zero
  identifiers and YAML 1.1 words such as `yes` still load as strings. Explicit
  tags and block scalars are outside the supported metadata dialect. Use an
  ordinary quoted string for text and escapes.
- Web settings come from the process environment. For a manual launch, export
  the private settings before running `prettynb-web`. The systemd and container
  profiles supply the process environment through their service configuration.
- Publisher file I/O uses the standard library. Upload and settings replacement
  preserve existing files on failed or cancelled writes.

The installed runtime no longer needs Pydantic, PyYAML, python-decouple or
aiofiles. The single-host SQLite deployment, serving stack and existing
credential formats carry forward. See the
[web deployment guide](https://github.com/wispsy/prettynb/blob/v0.16.0/docs/web.md)
for the supported upgrade and backup procedure.
