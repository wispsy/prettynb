# Pretty Notebook 0.18.0

Pretty Notebook 0.18.0 pairs with the `prettynb-web` 0.4 series on Python 3.14
or newer. Install through either `pip install prettynb-web` or
`pip install 'prettynb[web]'`.

- Auth Crypto 0.1.0 supplies scrypt password hashing and HS256 session signing.
  Existing valid sessions carry forward with the same signing secret. Accounts
  with bcrypt hashes require a password reset before their next password login.
- Reset through the account endpoint with a valid session or use the interactive
  `prettynb-web reset-password` command on the stopped site. A reset revokes the
  selected account's sessions and scoped credentials.
- Both default web installation routes use the same 15 first-party Python
  runtime distributions. This inventory covers the Python runtime. Browser
  assets, the host proxy and tools used to build and publish packages are
  accounted for separately.

Before upgrading, follow the [credential upgrade procedure](web.md#upgrade-existing-credentials-to-web-04)
and keep a complete stopped-site checkpoint for rollback to web 0.3.
