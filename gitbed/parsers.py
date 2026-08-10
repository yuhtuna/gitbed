import json
import logging
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


KICAD_NET_PATTERN = re.compile(r'\(net\s+\(code\s+\d+\)\s+\(name\s+"([^"]+)"\)\s+.*?\(node\s+\(ref\s+(\w+)\)\s+\(pin\s+(\w+)\)\)', re.DOTALL)
PROTEL_BLOCK_PATTERN = re.compile(r"\(\s*\n\s*([\w]+)\s*\n(.*?)\n\)", re.DOTALL)
PROTEL_NODE_PATTERN = re.compile(r"([\w]+)-([\w]+)")
PADS_SIGNAL_PATTERN = re.compile(r"\*SIGNAL\*\s+(\S+)(.*?)(?=\*SIGNAL\*|\*[A-Z-]+\*|\Z)", re.DOTALL)
PADS_NODE_PATTERN = re.compile(r"([a-zA-Z0-9_]+)\.([a-zA-Z0-9_]+)")
ORCAD_NET_PATTERN = re.compile(r"^(\S+);\s*(.*?)$", re.IGNORECASE | re.MULTILINE)
ORCAD_NODE_PATTERN = re.compile(r"([a-zA-Z0-9_]+)\.([a-zA-Z0-9_]+)")

def _process_net_map(net_map: Dict[str, List[Dict[str, str]]], change_type: str, source_name: str) -> List[Dict[str, Any]]:
    diffs = []
    for net_name, nodes in net_map.items():
        # Deduplicate nodes
        unique_nodes = []
        seen = set()
        for n in nodes:
            key = (n["component"], n["pin"])
            if key not in seen:
                seen.add(key)
                unique_nodes.append(n)

        if not unique_nodes:
            continue

        # Select primary component: prefer IC/MCU ('U'/'IC'), then Connector ('CN'/'J'), then first
        ic_nodes = [n for n in unique_nodes if n["component"].startswith("U") or n["component"].startswith("IC")]
        cn_nodes = [n for n in unique_nodes if n["component"].startswith("CN") or n["component"].startswith("J")]

        primary = ic_nodes[0] if ic_nodes else (cn_nodes[0] if cn_nodes else unique_nodes[0])
        pin_str = primary["pin"]
        new_pin = f"P{pin_str}" if not pin_str.startswith("P") else pin_str

        diffs.append({
            "signal_name": net_name,
            "primary_component": primary["component"],
            "component": primary["component"],
            "new_pin": new_pin,
            "connected_nodes": unique_nodes,
            "change_type": change_type,
            "description": f"Parsed {source_name} net '{net_name}' (Primary: {primary['component']} pin {primary['pin']}, total nodes: {len(unique_nodes)})",
        })

    logger.info(f"Parsed {len(diffs)} distinct net signals from {source_name} netlist data")
    return diffs


def parse_kicad_netlist(netlist_content: str) -> List[Dict[str, Any]]:
    """Parses S-expression / KiCad netlist format to extract net signal assignments."""
    diffs = []
    # Match KiCad net definitions: (net (code 1) (name "STATUS_LED") (node (ref U1) (pin 7)))
    matches = KICAD_NET_PATTERN.findall(netlist_content)

    for signal_name, ref, pin in matches:
        upper_sig = signal_name.upper()
        if "NC" not in upper_sig and "GND" not in upper_sig and "VCC" not in upper_sig:
            diffs.append({
                "component": ref,
                "signal_name": signal_name,
                "new_pin": f"P{pin}" if not pin.startswith("P") else pin,
                "change_type": "KICAD_NETLIST_SYNC",
                "description": f"Parsed KiCad net assignment for {signal_name} on {ref} pin {pin}",
            })

    logger.info(f"Parsed {len(diffs)} signal nets from KiCad netlist data")
    return diffs


def parse_altium_netlist(xml_content: str) -> List[Dict[str, Any]]:
    """Parses Altium XML / Netlist export format to extract net signal assignments and full hardware topology."""
    net_map: Dict[str, List[Dict[str, str]]] = {}

    # 1. XML Parsing
    try:
        root = ET.fromstring(xml_content)
        for net in root.findall(".//Net"):
            net_name = net.get("Name") or net.findtext("Name", "")
            if not net_name:
                continue
            upper_net = net_name.upper()
            if "GND" in upper_net or "VCC" in upper_net:
                continue

            nodes = []
            for node in net.findall(".//Node"):
                ref = node.get("ComponentRef", "U1")
                pin = node.get("Pin", "1")
                nodes.append({"component": ref, "pin": pin})

            if nodes:
                net_map[net_name] = nodes
    except Exception as exc:
        logger.warning(f"Altium XML parse fallback to regex: {exc}")
        # 2. Regex fallback for Protel format: ( \n NetName \n Node1-Pin1 \n )
        protel_blocks = PROTEL_BLOCK_PATTERN.findall(xml_content)
        for net_name, nodes_block in protel_blocks:
            if not net_name:
                continue
            upper_net = net_name.upper()
            if "GND" in upper_net or "VCC" in upper_net:
                continue
            nodes = PROTEL_NODE_PATTERN.findall(nodes_block)
            if nodes:
                node_list = [{"component": ref, "pin": pin} for ref, pin in nodes]
                net_map.setdefault(net_name, []).extend(node_list)

    return _process_net_map(net_map, "ALTIUM_NETLIST_SYNC", "Altium")

def parse_pads_netlist(content: str) -> List[Dict[str, Any]]:
    """Parses Mentor Graphics PADS netlist format."""
    net_map: Dict[str, List[Dict[str, str]]] = {}
    matches = PADS_SIGNAL_PATTERN.findall(content)
    for net_name, nodes_block in matches:
        if not net_name:
            continue
        upper_net = net_name.upper()
        if "GND" in upper_net or "VCC" in upper_net:
            continue
        nodes = PADS_NODE_PATTERN.findall(nodes_block)
        if nodes:
            net_map[net_name] = [{"component": ref, "pin": pin} for ref, pin in nodes]
    return _process_net_map(net_map, "PADS_NETLIST_SYNC", "PADS")


def parse_orcad_netlist(content: str) -> List[Dict[str, Any]]:
    """Parses OrCAD Telesis format netlist."""
    net_map: Dict[str, List[Dict[str, str]]] = {}
    nets_block = content
    if "$NETS" in content:
        nets_block = content.split("$NETS", 1)[1]

    matches = ORCAD_NET_PATTERN.findall(nets_block)
    for net_name, nodes_block in matches:
        if not net_name:
            continue
        upper_net = net_name.upper()
        if "GND" in upper_net or "VCC" in upper_net:
            continue
        nodes = ORCAD_NODE_PATTERN.findall(nodes_block)
        if nodes:
            net_map[net_name] = [{"component": ref, "pin": pin} for ref, pin in nodes]
    return _process_net_map(net_map, "ORCAD_NETLIST_SYNC", "OrCAD")
