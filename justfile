# Dev commands. `just` alone lists them.

# PowerShell on Windows, so no Unix shell is needed there.
set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# List the recipes.
[private]
default:
    @just --list

# Open the pricing tool window.
run:
    uv run tcg-pricer
