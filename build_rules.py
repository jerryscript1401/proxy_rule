"""Generate public Mihomo and Surge rules from the repository source list."""

import argparse
import http.client
import os
import re
from pathlib import Path

import yaml

from proxy_manager.fetch import download, source_url
from proxy_manager.rule_import import parse_ruleset, surge_match

MANIFEST = Path(__file__).with_name("sources.yaml")
INPUT_FORMATS = {"auto", "mihomo", "surge"}
OUTPUT_FORMATS = {"mihomo", "surge"}
USER_AGENT = "proxy-rule/1.0"


def load_sources():
    override = os.environ.get("RULE_SOURCES", "").strip()
    sources = yaml.safe_load(override or MANIFEST.read_text(encoding="utf-8"))
    if not isinstance(sources, dict) or not sources:
        raise ValueError("sources.yaml or RULE_SOURCES must contain at least one named source")
    return sources


def build_source(name, entry):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
        raise ValueError("Source names must use lowercase letters, digits, or hyphens")
    if not isinstance(entry, dict) or entry.keys() - {"url", "format", "targets", "license_url"}:
        raise ValueError(f"{name}: expected url, format, targets, or license_url")
    url = entry.get("url")
    source_format = entry.get("format", "auto")
    targets = entry.get("targets", ["mihomo", "surge"])
    if not isinstance(url, str):
        raise ValueError(f"{name}: set an HTTP(S) url")
    if not isinstance(source_format, str) or source_format not in INPUT_FORMATS:
        raise ValueError(f"{name}: format must be auto, mihomo, or surge")
    if (not isinstance(targets, list) or not targets
            or any(not isinstance(target, str) or target not in OUTPUT_FORMATS for target in targets)):
        raise ValueError(f"{name}: targets must list mihomo or surge")

    license_url = entry.get("license_url")
    if license_url is not None and not isinstance(license_url, str):
        raise ValueError(f"{name}: license_url must be an HTTP(S) URL")
    try:
        source_url(url)
        if license_url is not None:
            source_url(license_url)
        upstream = download(url, USER_AGENT)
        rules = parse_ruleset(upstream, source_format)
    except (ValueError, OSError, http.client.HTTPException) as exc:
        raise ValueError(f"{name}: {exc}") from None

    header = f"# Source: {url}\n# Converted by proxy_rule.\n"
    if license_url is not None:
        header += f"# License: {license_url}\n# License copy: ../licenses/{name}.txt\n"
    outputs = {}
    if "mihomo" in targets:
        outputs[f"mihomo/{name}.yaml"] = header + yaml.safe_dump(
            {"payload": rules}, allow_unicode=True, sort_keys=False, width=1000,
        )
    if "surge" in targets:
        converted = [surge_match(rule) for rule in rules]
        unsupported = sorted({rule.split(",", 1)[0] for rule, result in zip(rules, converted) if result is None})
        if unsupported:
            raise ValueError(f"{name}: Surge cannot represent these rules: {', '.join(unsupported)}")
        outputs[f"surge/{name}.list"] = header + "\n".join(converted) + "\n"
    print(f"{name}: {len(rules):,} rules", flush=True)
    return outputs, license_url


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        files = {}
        licenses = {}
        for name, entry in load_sources().items():
            outputs, license_url = build_source(name, entry)
            files.update(outputs)
            if license_url is not None:
                if license_url not in licenses:
                    licenses[license_url] = download(license_url, USER_AGENT)
                files[f"licenses/{name}.txt"] = licenses[license_url]
        for relative_path, content in files.items():
            path = args.output / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    except (ValueError, OSError, http.client.HTTPException, yaml.YAMLError) as exc:
        parser.exit(1, f"Build failed: {exc}\n")


if __name__ == "__main__":
    main()
