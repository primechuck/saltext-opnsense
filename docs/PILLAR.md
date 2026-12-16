# Pillar Reference

Connection settings live under `resources:opnsense:hosts` (recommended) or, for quick single-host
testing, under `opnsense:`. Other keys under `opnsense:` are optional inputs for convenience states.
Examples use `example.com` and RFC 5737 TEST-NET addresses.

## Resources connection fleet required

```yaml
# /srv/pillar/resources.sls
resources:
  opnsense:
    hosts:
      fw-01:
        host: fw-01.example.com
        proto: https
        verify_ssl: true
        api_key: REPLACE_ME
        api_secret: REPLACE_ME
        timeout: 30
```

Supported keys per host: `host`, `api_key`, `api_secret`, `proto` (default `https`), `verify_ssl`
(default `true`), `timeout` (default `30`). See [RESOURCES.md](RESOURCES.md).

Vault:

```yaml
resources:
  opnsense:
    hosts:
      fw-01:
        host: fw-01.example.com
        api_key: __slot__:salt:vault.read(secret/opnsense/fw-01/api_key)
        api_secret: __slot__:salt:vault.read(secret/opnsense/fw-01/api_secret)
```

## Direct single-host masterless testing

```yaml
opnsense:
  host: fw-01.example.com
  api_key: REPLACE_ME
  api_secret: REPLACE_ME
```

Resolution order: the first host under `resources:opnsense:hosts`, then `opnsense:` in pillar, then
`opnsense:` in the minion config.

## DNS convenience pillar-driven zero Jinja

```yaml
opnsense:
  cluster_parent: {hostname: cluster, domain: example.com}
  aliases:
    example.com: [www, git, auth]
  purge_aliases:
    example.com: [old-www]
```

Used by opnsense_dns.managed.

## Firewall, Kea, BIND, ACME

See [STATES.md](STATES.md) and the examples under `docs/tutorials/`.
