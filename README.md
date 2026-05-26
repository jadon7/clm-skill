# clm Agent Skill

拆了么 clm 的 Agent Skill。该仓库只维护 skill，不安装 clm CLI。

## Install

macOS:

```sh
mkdir -p ~/.agents/skills
if [ -d ~/.agents/skills/clm/.git ]; then git -C ~/.agents/skills/clm pull --ff-only; else git clone https://github.com/jadon7/clm-skill ~/.agents/skills/clm; fi
```

Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force "$HOME\.agents\skills" | Out-Null
if (Test-Path "$HOME\.agents\skills\clm\.git") { git -C "$HOME\.agents\skills\clm" pull --ff-only } else { git clone https://github.com/jadon7/clm-skill "$HOME\.agents\skills\clm" }
```

## Requirements

- clm CLI installed separately.
- Image2 capability available in the Agent environment.
- Python dependencies required by the bundled helper scripts.
