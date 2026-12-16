# saltext-opnsense

Manage [OPNsense](https://opnsense.org/) firewalls with [Salt](https://saltproject.io/).

This extension talks to the OPNsense REST API, so nothing needs to be installed on the
firewall itself. One Salt minion can manage many firewalls, and states are idempotent: a second
`state.apply` with no config changes reports zero changes.

You can use it to:

- Keep DNS (Unbound host overrides and aliases), DHCP (Kea), BIND zones, ACME certificates and
  firewall aliases in version-controlled Salt states.
- Call any OPNsense API endpoint from the Salt CLI, without waiting for someone to write a
  wrapper for it.
- Target firewalls like any other Salt resource: `salt -C 'T@opnsense' ...`.

Requires Salt 3008 or newer[^salt] and Python 3.12+. The bundled API definitions track
OPNsense 26.7.

## Install

On the minion that will manage your firewalls (and on the master, if you use one):

```bash
salt-pip install saltext-opnsense
salt '*' saltutil.sync_all
```

## Connect a firewall

1. In OPNsense, create an API key: **System → Access → Users**, edit a user, and add a key under
   **API keys**. You get a key and a secret.
2. Add the firewall to pillar under `resources:opnsense:hosts`. The key under `hosts` (`fw-01`
   below) is the name you'll target it by.

   ```yaml
   # /srv/pillar/resources.sls
   resources:
     opnsense:
       hosts:
         fw-01:
           host: fw-01.example.com
           api_key: YOUR_KEY
           api_secret: YOUR_SECRET
           verify_ssl: true
   ```

3. Assign that pillar to the managing minion in `top.sls`, then refresh and check the connection:

   ```bash
   salt '*' saltutil.refresh_pillar
   salt -C 'T@opnsense' test.ping
   salt -C 'T@opnsense:fw-01' opnsense.doctor
   ```

`opnsense.doctor` reports `status: OK` along with the firewall's firmware status. If it reports
an error, see [Troubleshooting](docs/QUICKSTART.md#6-troubleshooting).

Add more firewalls by adding more entries under `hosts`. For Vault-backed secrets, masterless
setups and pairing each firewall with an SSH resource, see [docs/RESOURCES.md](docs/RESOURCES.md).

## Try it from the CLI

```bash
# List firewall aliases
salt -C 'T@opnsense:fw-01' opnsense.search firewall alias item

# List Unbound DNS aliases as fqdn -> parent
salt -C 'T@opnsense:fw-01' opnsense_dns.list_aliases_simple

# Discover what the API offers
salt -C 'T@opnsense:fw-01' opnsense.list_api_modules
salt -C 'T@opnsense:fw-01' opnsense.list_api_actions unbound settings

# Call any endpoint directly
salt -C 'T@opnsense:fw-01' opnsense.call kea dhcpv4 searchSubnet
```

Every endpoint is also available as its own function, named `opnsense.<module>_<controller>_<action>`,
for example `opnsense.unbound_settings_search_host_alias`.

## Write states

`opnsense.item_present` and `opnsense.item_absent` work for any OPNsense object. You say what
the object should look like and how to find it; the state works out whether to add, update or
leave it alone, then applies the change on the firewall.

```yaml
# A firewall alias
testnet_alias:
  opnsense.item_present:
    - module: firewall
    - controller: alias
    - type: item
    - match: {name: TESTNET}
    - data: {name: TESTNET, type: network, content: "192.0.2.0/24"}

# A BIND record. The zone is given by name; the state looks up its ID for you.
www_record:
  opnsense.item_present:
    - module: bind
    - controller: record
    - type: record
    - match: {domain: example.com, name: www, type: A}
    - data: {domain: example.com, name: www, type: A, value: 192.0.2.10, enabled: "1"}
```

For Unbound DNS aliases there is a shorter batch state that reads its list from pillar and
reloads Unbound once at the end:

```yaml
dns:
  opnsense_dns.managed:
    - parent: cluster.example.com
    - aliases:
        example.com: [www, git, auth]
    - purge:
        example.com: [old-www]
```

Always try a change with `test=True` first:

```bash
salt -C 'T@opnsense:fw-01' state.apply opnsense.dns test=True
```

More examples (Kea reservations, ACME certificates, batch states) are in
[docs/STATES.md](docs/STATES.md) and [docs/tutorials/states/](docs/tutorials/states/).
Before managing firewall filter rules, read [docs/FIREWALL_SAFETY.md](docs/FIREWALL_SAFETY.md).

## Documentation

| Guide | What's in it |
|---|---|
| [Quickstart](docs/QUICKSTART.md) | A first install and DNS state, end to end, with troubleshooting |
| [Install](docs/INSTALL.md) | Install options and how to verify |
| [Resources](docs/RESOURCES.md) | Managing many firewalls, targeting, masterless, SSH pairing |
| [Pillar](docs/PILLAR.md) | Every supported pillar key, including Vault secrets |
| [States](docs/STATES.md) | State reference and examples by service |
| [API](docs/API.md) | Calling endpoints directly and discovering what exists |
| [Firewall safety](docs/FIREWALL_SAFETY.md) | Changing filter rules without locking yourself out |
| [Architecture](docs/ARCHITECTURE.md) | How the extension is built |
| [Development](docs/DEVELOPMENT.md) | Tests, code generation, releases |

## Contributing

Bug reports and pull requests are welcome. [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) covers
setting up a dev environment, running the tests and regenerating the API definitions when
OPNsense ships a new release. The rules every change must follow, for people and coding agents
alike, are in [AGENTS.md](AGENTS.md).

User-facing changes need a changelog fragment in `changelog/`; see
[changelog/README.md](changelog/README.md). Release history is in [CHANGELOG.md](CHANGELOG.md).

## License

MIT

[^salt]: Salt 3008 introduced Salt Resources, which this extension is built on. Releases from
    1.0.0 on do not support older Salt versions or the proxy minion that earlier releases used. If
    you are upgrading from a proxy minion setup, move your connection settings to
    `resources:opnsense:hosts` as shown above.
