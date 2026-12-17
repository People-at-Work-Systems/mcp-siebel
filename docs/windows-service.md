# Running mcp-siebel-http as a Windows service

mcp-siebel has no Windows service code of its own. Wrap `mcp-siebel-http.exe`
in a service host. This guide uses [WinSW](https://github.com/winsw/winsw)
2.12.0: it is one exe and an XML file. It restarts the process on failure,
rolls the logs and sets environment variables. NSSM does the same job, but its
last release was in 2017.

## 1. Install the package

Install into a folder the service account can read, not a user profile:

```powershell
py -3.13 -m venv C:\mcp-siebel\.venv
C:\mcp-siebel\.venv\Scripts\pip install "<path-to-mcp-siebel-checkout>[http]"
```

A venv created from a per-user Python (for example one installed by `uv`)
points back into that user's profile. Other accounts can't read it, so the
service would fail to start unless it ran as LocalSystem. Use a machine-wide
Python for the venv.

## 2. Get WinSW and check it

Download `WinSW-x64.exe` v2.12.0 from
`https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe` and
save it as `C:\mcp-siebel\service\mcp-siebel-svc.exe`. WinSW reads the XML
file that has the same base name as the exe.

The release publishes no checksum and the exe is **not Authenticode-signed**.
Check it against the value we recorded, and clear it with your security team:

```powershell
Get-FileHash C:\mcp-siebel\service\mcp-siebel-svc.exe -Algorithm SHA256
# expected: 05B82D46AD331CC16BDC00DE5C6332C1EF818DF8CEEFCD49C726553209B3A0DA
# size:     18,243,033 bytes
```

## 3. Write the service definition

`C:\mcp-siebel\service\mcp-siebel-svc.xml`:

```xml
<service>
  <id>mcp-siebel</id>
  <name>mcp-siebel</name>
  <description>MCP server for Siebel CRM</description>

  <executable>C:\mcp-siebel\.venv\Scripts\mcp-siebel-http.exe</executable>
  <arguments>--config C:\mcp-siebel\config\config.json</arguments>
  <workingdirectory>C:\mcp-siebel\config</workingdirectory>

  <!-- Secrets only. Everything else — including the auth section — goes in
       config.json. -->
  <env name="SIEBEL_OAUTH_CLIENT_SECRET" value="..."/>
  <env name="PYTHONUNBUFFERED" value="1"/>

  <startmode>Automatic</startmode>
  <delayedAutoStart>true</delayedAutoStart>
  <onfailure action="restart" delay="10 sec"/>
  <onfailure action="restart" delay="30 sec"/>
  <onfailure action="restart" delay="60 sec"/>
  <resetfailure>1 hour</resetfailure>
  <stoptimeout>15 sec</stoptimeout>

  <logpath>C:\mcp-siebel\service\logs</logpath>
  <log mode="roll-by-size">
    <sizeThreshold>10240</sizeThreshold>
    <keepFiles>8</keepFiles>
  </log>
</service>
```

`config.json` is the one consolidated configuration file: `base_url`,
`ca_bundle`, `http_host`, `http_port`, any tuning, and the `auth` section that
selects the Siebel-side auth mode. Start from
[`config.prod.example.json`](../config.prod.example.json) (or
[`config.dev.example.json`](../config.dev.example.json) for a dev box); every
key is described in [configuration.md](configuration.md).

Secrets in the XML are readable by anyone who can read the file. Restrict the
file's ACL to Administrators and the service account, or set the secret as a
machine environment variable instead.

Python's `httpx` does not use the Windows certificate store. If Siebel or the
IdP use an internal CA, export the root as PEM and point `ca_bundle` at it.

## 4. Install, firewall, start (elevated PowerShell)

```powershell
cd C:\mcp-siebel\service
.\mcp-siebel-svc.exe install
New-NetFirewallRule -DisplayName "mcp-siebel 8201 (edge only)" -Direction Inbound `
  -Action Allow -Protocol TCP -LocalPort 8201 -RemoteAddress <edge-address> -Profile Any
.\mcp-siebel-svc.exe start
Invoke-RestMethod http://127.0.0.1:8201/health
```

Allow rules add up. If Windows has already created an "allow any" inbound rule
for `python.exe` (it offers one the first time a Python process listens), the
port is open to everyone regardless of the rule above. Either remove that rule
or add a **block** rule for the port covering every address except the edge.
Block rules win over allow rules. Loopback is never filtered.

Bind address: binding `http_host` to the one interface the edge uses is
tighter than a firewall rule. Use `0.0.0.0` plus the firewall only when that
interface may not exist yet at boot (for example a WSL or Hyper-V virtual
adapter).

## 5. Run as a low-privilege account

LocalSystem works but is more than the server needs. Better choices:

- a virtual account: in the XML add
  `<serviceaccount><username>NT SERVICE\mcp-siebel</username></serviceaccount>`
  and grant `NT SERVICE\mcp-siebel` read access to `C:\mcp-siebel` and write
  access to `C:\mcp-siebel\service\logs`;
- a gMSA, if your domain uses them.

## 6. Operate

```powershell
.\mcp-siebel-svc.exe status
Restart-Service mcp-siebel
Get-Content .\logs\mcp-siebel-svc.err.log -Tail 30 -Wait
.\mcp-siebel-svc.exe stop; .\mcp-siebel-svc.exe uninstall
```

uvicorn's access lines go to `*.out.log`. Startup messages, warnings and Siebel
errors go to `*.err.log`. WinSW's own log is `*.wrapper.log`. While the service
runs, Explorer shows 0 bytes for the open log files; the content is there and
`Get-Content` reads it.

Settings are read at startup. After changing `config.json` or the XML,
restart the service. The tool spec is the exception: edits to it are
hot-reloaded.
