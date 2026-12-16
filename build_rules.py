"""Generate public Mihomo and Surge rules from the repository source list."""

import argparse
from collections import Counter
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from urllib.parse import urljoin

import yaml

from proxy_manager.fetch import connect_public, download, source_url
from proxy_manager.rule_import import (
    classical_rule,
    parse_ruleset,
    surge_domain_rule,
    surge_match,
    surge_text_rule,
)

INPUT_FORMATS = {"auto", "mihomo", "surge"}
OUTPUT_FORMATS = {"mihomo", "surge"}
USER_AGENT = "proxy-rule/1.0"
MAX_SOURCE_BYTES = 32 * 1024 * 1024
MAX_PUBLISHED_BYTES = 20_000_000
MAX_SURGE_RULES = 1_000_000
MIHOMO_IGNORED_SURGE_TYPES = {"PROCESS-NAME", "USER-AGENT", "URL-REGEX"}
DOMAIN_GLOB = re.compile(r"[a-zA-Z0-9_*?-]+(?:\.[a-zA-Z0-9_*?-]+)*")
ADBLOCK_MODIFIER = re.compile(r"\^?\$(?:important|badfilter)$")


def load_sources():
    raw_sources = os.environ.get("RULE_SOURCES", "").strip()
    if not raw_sources:
        raise ValueError("Set the GitHub Actions repository variable RULE_SOURCES before publishing")
    sources = yaml.safe_load(raw_sources)
    if not isinstance(sources, dict) or not sources:
        raise ValueError("RULE_SOURCES must be a YAML mapping with at least one named source")
    return sources


def download_rules(value, destination):
    """Spool a public rule file once so both targets use the same response."""
    deadline = time.monotonic() + 60
    for _ in range(5):
        url = source_url(value)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("upstream download timed out")
        connection_type = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(url.hostname, url.port, timeout=min(8, remaining))
        connection._create_connection = connect_public
        try:
            path = url.path or "/"
            if url.query:
                path += "?" + url.query
            connection.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308} and response.getheader("Location"):
                value = urljoin(value, response.getheader("Location"))
                continue
            if response.status != 200:
                raise ValueError(f"upstream returned HTTP {response.status}")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("upstream returned an unexpected content encoding")
            with destination.open("wb") as output:
                received = 0
                while chunk := response.read1(65536):
                    if time.monotonic() > deadline:
                        raise ValueError("upstream download timed out")
                    received += len(chunk)
                    if received > MAX_SOURCE_BYTES:
                        raise ValueError("upstream exceeds 32 MiB")
                    output.write(chunk)
            return
        finally:
            connection.close()
    raise ValueError("too many upstream redirects")


def surge_to_mihomo(line, kind, operand):
    if "," not in line:
        return surge_domain_rule(line)
    if kind == "DOMAIN-WILDCARD" and DOMAIN_GLOB.fullmatch(operand):
        return f"DOMAIN-WILDCARD,{operand.lower()}"
    domain = operand.rstrip(".")
    if (kind in {"DOMAIN", "DOMAIN-SUFFIX"} and ("*" in domain or "?" in domain)
            and DOMAIN_GLOB.fullmatch(domain)):
        # Keep the original exact or suffix scope, with wildcards confined to a DNS label.
        prefix = r"(?:[^.]+\.)*" if kind == "DOMAIN-SUFFIX" else ""
        pattern = re.escape(domain.lower()).replace(r"\*", "[^.]*").replace(r"\?", "[^.]")
        return rf"DOMAIN-REGEX,(?i)^{prefix}{pattern}$"
    return surge_text_rule(line)


def write_surge_as_mihomo(name, source, output, header, overrides):
    replacements = {pattern: classical_rule(f"DOMAIN,{domain}") for pattern, domain in overrides.items()}
    skipped = Counter()
    count = converted = replaced = 0
    with source.open(encoding="utf-8-sig") as upstream, output.open("w", encoding="utf-8") as target:
        target.write(header + "payload:\n")
        for line_number, raw_line in enumerate(upstream, 1):
            line = raw_line.strip()
            if not line or line.startswith(("#", "//", ";")):
                continue
            count += 1
            if count > MAX_SURGE_RULES:
                raise ValueError(f"upstream exceeds {MAX_SURGE_RULES:,} rules")
            if len(line) > 1000 or any(ord(char) < 32 or ord(char) == 127 for char in line):
                raise ValueError(f"invalid rule on line {line_number}")
            raw_kind, _, operand = line.partition(",")
            kind = raw_kind.strip().upper()
            operand = operand.strip()
            if kind in {"DOMAIN", "DOMAIN-SUFFIX"} and ADBLOCK_MODIFIER.search(operand):
                skipped["ADBLOCK-MODIFIER"] += 1
                continue
            if kind in MIHOMO_IGNORED_SURGE_TYPES and operand:
                match = replacements.get(operand) if kind == "URL-REGEX" else None
                if match is None:
                    skipped[kind] += 1
                    continue
                replaced += 1
            else:
                try:
                    match = surge_to_mihomo(line, kind, operand)
                except ValueError:
                    raise ValueError(f"cannot convert Surge rule on line {line_number} ({kind})") from None
            target.write("- " + json.dumps(match, ensure_ascii=False) + "\n")
            converted += 1
        if not count:
            raise ValueError("upstream contains no rules")
        if not converted:
            target.write("  []\n")
    details = ", ".join(f"{kind}={total}" for kind, total in sorted(skipped.items()))
    print(f"{name}: Mihomo {converted:,}/{count:,} rules, "
          f"{replaced} URL-REGEX mapped to domains, skipped {details or 'none'}", flush=True)


def build_source(name, entry, staging, upstream, licenses):
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name):
        raise ValueError("Source names must use lowercase letters, digits, or hyphens")
    if not isinstance(entry, dict) or entry.keys() - {"url", "format", "targets", "license_url", "mihomo_url_overrides"}:
        raise ValueError("expected url, format, targets, license_url, or mihomo_url_overrides")
    url = entry.get("url")
    source_format = entry.get("format", "auto")
    targets = entry.get("targets", ["mihomo", "surge"])
    if not isinstance(url, str):
        raise ValueError("set an HTTP(S) url")
    if not isinstance(source_format, str) or source_format not in INPUT_FORMATS:
        raise ValueError("format must be auto, mihomo, or surge")
    if (not isinstance(targets, list) or not targets
            or any(not isinstance(target, str) or target not in OUTPUT_FORMATS for target in targets)):
        raise ValueError("targets must list mihomo or surge")
    overrides = entry.get("mihomo_url_overrides", {})
    if (not isinstance(overrides, dict)
            or any(not isinstance(key, str) or not key.strip() or not isinstance(domain, str)
                   for key, domain in overrides.items())):
        raise ValueError("mihomo_url_overrides must map Surge URL-REGEX patterns to domain names")
    if overrides and (source_format != "surge" or "mihomo" not in targets):
        raise ValueError("mihomo_url_overrides needs a Surge source and a Mihomo target")

    license_url = entry.get("license_url")
    if license_url is not None and not isinstance(license_url, str):
        raise ValueError("license_url must be an HTTP(S) URL")
    header = f"# Source: {url}\n# Converted by proxy_rule.\n"
    if license_url is not None:
        source_url(license_url)
        header += f"# License: {license_url}\n# License copy: ../licenses/{name}.txt\n"

    download_rules(url, upstream)
    mihomo = staging / "mihomo" / f"{name}.yaml"
    surge = staging / "surge" / f"{name}.list"
    if source_format == "surge":
        if "mihomo" in targets:
            write_surge_as_mihomo(name, upstream, mihomo, header, overrides)
        if "surge" in targets:
            shutil.copyfile(upstream, surge)
            print(f"{name}: Surge source mirrored", flush=True)
    else:
        rules = parse_ruleset(upstream.read_text(encoding="utf-8-sig"), source_format)
        if "mihomo" in targets:
            mihomo.write_text(header + yaml.safe_dump(
                {"payload": rules}, allow_unicode=True, sort_keys=False, width=1000,
            ), encoding="utf-8")
        if "surge" in targets:
            converted = [surge_match(rule) for rule in rules]
            unsupported = sorted({rule.split(",", 1)[0] for rule, result in zip(rules, converted) if result is None})
            if unsupported:
                raise ValueError(f"Surge cannot represent these rules: {', '.join(unsupported)}")
            surge.write_text(header + "\n".join(converted) + "\n", encoding="utf-8")
        print(f"{name}: {len(rules):,} rules", flush=True)

    for output in (mihomo, surge):
        if output.exists() and output.stat().st_size > MAX_PUBLISHED_BYTES:
            raise ValueError(f"{output.parent.name} output exceeds the 20 MB jsDelivr file limit")
    if license_url is not None:
        if license_url not in licenses:
            licenses[license_url] = download(license_url, USER_AGENT)
        (staging / "licenses" / f"{name}.txt").write_text(licenses[license_url], encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="proxy-rule-") as temp:
            staging = Path(temp) / "output"
            for kind in ("mihomo", "surge", "licenses"):
                (staging / kind).mkdir(parents=True)
            licenses = {}
            for name, entry in load_sources().items():
                try:
                    build_source(name, entry, staging, Path(temp) / "upstream", licenses)
                except (ValueError, OSError, http.client.HTTPException, yaml.YAMLError) as exc:
                    raise ValueError(f"{name}: {exc}") from None
            shutil.copytree(staging, args.output, dirs_exist_ok=True)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        parser.exit(1, f"Build failed: {exc}\n")


if __name__ == "__main__":
    main()
