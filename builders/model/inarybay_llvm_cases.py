"""The per-case llvm inarybay suites (inarybay_llvm_formats_test, inarybay_llvm_network_test) as the registry and
the test file writer (builders.model) see them: a `Suite` names the setup module, the apps' file prefix, the builder
module and the cases' labels (the crate's test functions; the scripts are checked against them when built). This
module imports nothing of the builders, so the registry can import it."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Suite:
    setup_file: str
    prefix: str
    builder: str
    labels: tuple

    def case_file(self, label):
        """The module file of the case `label`."""
        return self.prefix + label.replace("_", "-") + ".atz"

    def entries(self):
        """The registry entries: the setup module, then one app per case (the builder's `part` is the label)."""
        return [(self.setup_file, self.builder, ("setup",))] + [
            (self.case_file(label), self.builder, (label,)) for label in self.labels
        ]


FORMATS = Suite(
    "inarybay-llvm-formats-test-setup.atz",
    "inarybay-llvm-formats-",
    "inarybay_llvm_formats_test",
    (
        "bench_msg",
        "dns",
        "dns_name_standalone",
        "expr_sum",
        "ipv4",
        "ipv4_frag",
        "labels",
        "lowheap",
        "mqtt",
        "mqtt_long",
        "mqtt_pingreq",
        "png",
        "png_crc",
        "png_errors",
        "sized_at",
        "sized_scan",
        "table",
        "table_sparse",
        "tcp",
        "trailer",
        "trailer_derived",
        "trailer_errors",
        "tree_inconsistent_param",
        "tree_narrow",
        "tree_wide",
        "websocket_masked",
        "websocket_u16",
        "websocket_u64",
        "websocket_unmasked",
        "zip",
        "zip_errors",
    ),
)
NETWORK = Suite(
    "inarybay-llvm-network-test-setup.atz",
    "inarybay-llvm-network-",
    "inarybay_llvm_network_test",
    (
        "dhcp",
        "dns_response",
        "ethernet_arp",
        "ethernet_ipv4_udp",
        "ethernet_qinq_ipv4_icmp",
        "ethernet_vlan_ipv6_tcp",
        "http2",
        "ntp",
        "tls12_client_flight_real",
        "tls12_server_flight_real",
        "tls13_server_hello_real",
        "tls_client_hello",
        "tls_client_hello_real_12",
        "tls_client_hello_real_13",
        "tls_record_layer_12_client",
        "tls_record_layer_12_server",
        "tls_record_layer_13_client",
        "tls_record_layer_13_server",
    ),
)
SUITES = [FORMATS, NETWORK]
