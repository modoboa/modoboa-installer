"""SSL tools."""

import os
import sys

from . import package
from . import utils


class CertificateBackend:
    """Base class."""

    def __init__(self, config):
        """Set path to certificates."""
        self.config = config

    def overwrite_existing_certificate(self):
        """Check if certificate already exists."""
        if os.path.exists(self.config.get("general", "tls_key_file")):
            if not self.config.getboolean("general", "force"):
                answer = utils.user_input(
                    "Overwrite the existing SSL certificate? (y/N) ")
                if not answer.lower().startswith("y"):
                    return False
        return True

    def generate_cert(self):
        """Create a certificate."""
        pass

    def upgrade_cert(self):
        """Complete certificates created by an older installer."""
        pass


class ManualCertificate(CertificateBackend):
    """Use certificate provided."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        path_correct = True
        self.tls_cert_file_path = self.config.get("certificate",
                                                  "tls_cert_file_path")
        self.tls_key_file_path = self.config.get("certificate",
                                                 "tls_key_file_path")

        if not os.path.exists(self.tls_key_file_path):
            utils.error("'tls_key_file_path' path is not accessible")
            path_correct = False
        if not os.path.exists(self.tls_cert_file_path):
            utils.error("'tls_cert_file_path' path is not accessible")
            path_correct = False

        if not path_correct:
            sys.exit(1)

        self.config.set("general", "tls_key_file",
                        self.tls_key_file_path)
        self.config.set("general", "tls_cert_file",
                        self.tls_cert_file_path)


class SelfSignedCertificate(CertificateBackend):
    """Create a self signed certificate."""

    def __init__(self, *args, **kwargs):
        """Sanity checks."""
        super().__init__(*args, **kwargs)
        if self.config.has_option("general", "tls_key_file"):
            # Compatibility
            return
        hostname = self.config.get("general", "hostname")
        for base_dir in ["/etc/pki/tls", "/etc/ssl"]:
            if os.path.exists(base_dir):
                self.config.set(
                    "general", "tls_key_file",
                    "{}/private/{}.key".format(base_dir, hostname))
                self.config.set(
                    "general", "tls_cert_file",
                    "{}/certs/{}.cert".format(base_dir, hostname))
                return
        raise RuntimeError("Cannot find a directory to store certificate")

    def generate_cert(self):
        """Create a certificate."""
        if not self.overwrite_existing_certificate():
            return
        utils.printcolor(
            "Generating new self-signed certificate", utils.YELLOW)
        utils.exec_cmd(
            "openssl req -new -newkey rsa:4096 -days 365 -nodes -x509 "
            "-subj '/CN={}' -keyout {} -out {}".format(
                self.config.get("general", "hostname"),
                self.config.get("general", "tls_key_file"),
                self.config.get("general", "tls_cert_file"))
        )


class LetsEncryptCertificate(CertificateBackend):
    """Create a certificate using letsencrypt."""

    def __init__(self, *args, **kwargs):
        """Update config."""
        super().__init__(*args, **kwargs)
        self.hostname = self.config.get("general", "hostname")
        self.config.set("general", "tls_cert_file", (
            "/etc/letsencrypt/live/{}/fullchain.pem".format(self.hostname)))
        self.config.set("general", "tls_key_file", (
            "/etc/letsencrypt/live/{}/privkey.pem".format(self.hostname)))
        self.autoconfig_names = [
            "{}.{}".format(prefix, self.config.get("general", "domain"))
            for prefix in ["autoconfig", "autodiscover"]
        ]
        self._use_autoconfig_cert()

    def _use_autoconfig_cert(self):
        """Serve auto-configuration with its own certificate, if any."""
        cert_dir = "/etc/letsencrypt/live/{}".format(self.autoconfig_names[0])
        if os.path.exists(cert_dir):
            self.config.set("general", "autoconfig_tls_cert_file",
                            "{}/fullchain.pem".format(cert_dir))
            self.config.set("general", "autoconfig_tls_key_file",
                            "{}/privkey.pem".format(cert_dir))

    def install_certbot(self):
        """Install certbot script to generate cert."""
        package.backend.update()
        if utils.dist_name() == "ubuntu":
            package.backend.install("software-properties-common")
            utils.exec_cmd("add-apt-repository -y universe")
            package.backend.update()
        package.backend.install("certbot")
        # Nginx plugin certbot
        if (
                self.config.has_option("nginx", "enabled") and
                self.config.getboolean("nginx", "enabled")
        ):
            package.backend.install("python3-certbot-nginx")

    def generate_autoconfig_cert(self, authenticator):
        """Create the auto-configuration certificate, return success."""
        # Separate certificate: missing DNS records must not block the main one
        code, _output = utils.exec_cmd(
            "certbot certonly -n --{} --cert-name {} -d {} -m {} "
            "--agree-tos".format(
                authenticator, self.autoconfig_names[0],
                " -d ".join(self.autoconfig_names),
                self.config.get("letsencrypt", "email")))
        if code:
            utils.printcolor(
                "Failed to generate a certificate for {}, check their DNS "
                "records. Mail clients will get their configuration over "
                "HTTP only.".format(" and ".join(self.autoconfig_names)),
                utils.YELLOW)
            return False
        self._use_autoconfig_cert()
        return True

    def upgrade_cert(self):
        """Add the auto-configuration certificate if it is missing."""
        if self.config.has_option("general", "autoconfig_tls_cert_file"):
            return
        # nginx already holds port 80, and renews certificates this way
        self.generate_autoconfig_cert("nginx")

    def generate_cert(self):
        """Create a certificate."""
        utils.printcolor(
            "Generating new certificate using letsencrypt", utils.YELLOW)
        self.install_certbot()
        code, output = utils.exec_cmd(
            "certbot certonly -n --standalone -d {} -m {} --agree-tos"
            .format(
                self.hostname, self.config.get("letsencrypt", "email")))
        if code:
            utils.error("Failed to generate a certificate for {}: {}".format(
                self.hostname, output.decode()))
            sys.exit(1)
        with open("/etc/cron.d/letsencrypt", "w") as fp:
            fp.write("0 */12 * * * root certbot renew "
                     "--quiet\n")
        lineages = [self.hostname]
        if self.generate_autoconfig_cert("standalone"):
            lineages.append(self.autoconfig_names[0])
        pattern = "s/authenticator = standalone/authenticator = nginx/"
        for lineage in lineages:
            cfg_file = "/etc/letsencrypt/renewal/{}.conf".format(lineage)
            utils.exec_cmd("perl -pi -e '{}' {}".format(pattern, cfg_file))
        hook = "/etc/letsencrypt/renewal-hooks/deploy/reload-services.sh"
        with open(hook, "w") as fp:
            fp.write(f"""#!/bin/bash

HOSTNAME=$(basename $RENEWED_LINEAGE)

if [ "$HOSTNAME" = "{self.hostname}" ]
then
	systemctl reload dovecot
	systemctl reload postfix
fi
""")
        # certbot silently skips hooks that are not executable
        os.chmod(hook, 0o755)


def get_backend(config):
    """Return the appropriate backend."""
    cert_type = config.get("certificate", "type")
    if cert_type == "letsencrypt":
        return LetsEncryptCertificate(config)
    if cert_type == "manual":
        return ManualCertificate(config)
    return SelfSignedCertificate(config)
