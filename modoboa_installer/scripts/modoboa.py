"""Modoboa related tasks."""

import json
import os
import pwd
import random
import re
import shutil
import stat

from .. import compatibility_matrix
from .. import python
from .. import system
from .. import utils

from . import base
from . import redis

# Users of the Modoboa workers, but not www-data which shares the main group
SECRETS_GROUP = "modoboa-secrets"
CONSTRAINTS_URL = "https://github.com/modoboa/modoboa/releases/{}/constraints.txt"


class Modoboa(base.Installer):
    """Modoboa installation."""

    appname = "modoboa"
    no_daemon = True
    packages = [
        "build-essential", "python3-dev", "libxml2-dev", "libxslt-dev",
        "libjpeg-dev", "librrd-dev", "rrdtool", "libffi-dev", "cron",
        "libssl-dev", "supervisor", "pkg-config",
        "libcairo2-dev", "libmagic-dev"
    ]
    config_files = [
        "crontab=/etc/cron.d/modoboa",
        "sudoers=/etc/sudoers.d/modoboa",
        "supervisor=/etc/supervisor/conf.d/policyd.conf",
    ]
    with_db = True
    with_user = True

    def __init__(self, *args, **kwargs):
        """Get configuration."""
        super().__init__(*args, **kwargs)
        self.venv_path = self.config.get("modoboa", "venv_path")
        self.instance_path = self.config.get("modoboa", "instance_path")
        self.extensions = self.config.get("modoboa", "extensions").split()
        self.devmode = self.config.getboolean("modoboa", "devmode")
        self.amavis_enabled = self.config.getboolean("amavis", "enabled")
        self.rspamd_enabled = self.config.getboolean("rspamd", "enabled")
        self.dovecot_enabled = self.config.getboolean("dovecot", "enabled")
        self.opendkim_enabled = self.config.getboolean("opendkim", "enabled")
        self.dkim_cron_enabled = False

    def is_extension_ok_for_version(self, extension, version):
        """Check if extension can be installed with this modo version."""
        version = utils.convert_version_to_int(version)
        if extension in compatibility_matrix.EXTENSIONS_AVAILABILITY:
            min_version = compatibility_matrix.EXTENSIONS_AVAILABILITY[extension]
            min_version = utils.convert_version_to_int(min_version)
            return version >= min_version
        if extension in compatibility_matrix.REMOVED_EXTENSIONS:
            max_version = compatibility_matrix.REMOVED_EXTENSIONS[extension]
            max_version = utils.convert_version_to_int(max_version)
            return version < max_version
        return True

    def get_constraints_url(self, version, beta):
        """Return the URL of the dependency versions tested with a release."""
        if version == "latest":
            # GitHub's latest release is the latest stable one
            return None if beta else CONSTRAINTS_URL.format("latest/download")
        min_version = compatibility_matrix.CONSTRAINTS_MIN_VERSION
        if (utils.convert_version_to_int(version) <
                utils.convert_version_to_int(min_version)):
            return None
        # Release tags always have 3 numbers
        version += ".0" * (2 - version.count("."))
        return CONSTRAINTS_URL.format(f"download/{version}")

    def _setup_venv(self):
        """Prepare a dedicated virtualenv."""
        python.setup_virtualenv(self.venv_path, sudo_user=self.user)
        packages = []
        version = self.config.get("modoboa", "version")
        extras = "postgresql"
        if self.dbengine != "postgres":
            extras = "mysql"
        if self.devmode:
            extras += ",dev"
        if version == "latest":
            packages.append(f"modoboa[{extras}]")
            self.extensions = [
                extension for extension in self.extensions
                if extension not in compatibility_matrix.REMOVED_EXTENSIONS
            ]
        else:
            packages.append(f"modoboa[{extras}]=={version}")
            self.extensions = [
                extension for extension in self.extensions
                if self.is_extension_ok_for_version(extension, version)
            ]
        packages += self.extensions
        beta = self.config.getboolean("modoboa", "install_beta")
        python.install_packages(
            packages, self.venv_path,
            upgrade=self.upgrade,
            sudo_user=self.user,
            beta=beta,
            constraints=self.get_constraints_url(version, beta)
        )

    @property
    def redis_url(self) -> str:
        """Return the URL used to connect to Redis."""
        return redis.get_url(self.config)

    def pre_run(self):
        """Fail early if the selected version cannot use a custom Redis URL."""
        if self.redis_url != redis.DEFAULT_URL:
            self._check_redisurl_support()

    def _check_redisurl_support(self):
        """Make sure the selected Modoboa version supports --redisurl."""
        version = self.config.get("modoboa", "version")
        if version == "latest":
            return
        min_version = compatibility_matrix.REDIS_URL_MIN_VERSION
        if (utils.convert_version_to_int(version) <
                utils.convert_version_to_int(min_version)):
            raise utils.FatalError(
                "Using a custom Redis server requires Modoboa {} or "
                "later (selected version: {}).".format(min_version, version)
            )

    def _deploy_instance(self):
        """Deploy Modoboa."""
        target = os.path.join(self.home_dir, "instance")
        previous_instance = None
        if os.path.exists(target):
            condition = (
                not self.upgrade and
                not self.config.getboolean("general", "force")
            )
            if condition:
                utils.printcolor(
                    "Target directory for Modoboa deployment ({}) already "
                    "exists. If you choose to continue, it will be removed."
                    .format(target),
                    utils.YELLOW
                )
                answer = utils.user_input("Do you confirm? (Y/n) ")
                if answer.lower().startswith("n"):
                    return
            # Kept until the new instance is deployed, in case it fails
            previous_instance = "{}.old".format(target)
            if os.path.exists(previous_instance):
                shutil.rmtree(previous_instance)
            os.rename(target, previous_instance)

        prefix = ". {}; ".format(
            os.path.join(self.venv_path, "bin", "activate"))
        if self.amavis_enabled:
            self.extensions += ["modoboa.amavis"]
        if self.rspamd_enabled:
            self.extensions += ["modoboa.rspamd"]
        args = [
            "--collectstatic",
            "--timezone", self.config.get("modoboa", "timezone"),
            "--domain", self.config.get("general", "hostname"),
            "--extensions", " ".join(self.extensions),
            "--dont-install-extensions",
            "--dburl", "'default:{}://{}:{}@{}:{}/{}'".format(
                self.config.get("database", "engine"),
                self.dbuser, self.dbpasswd, self.dbhost, self.dbport,
                self.dbname
            )
        ]
        if self.redis_url != redis.DEFAULT_URL:
            args += ["--redisurl", "'{}'".format(self.redis_url)]
        if self.devmode:
            args = ["--devel"] + args
        if self.amavis_enabled:
            args += [
                "'amavis:{}://{}:{}@{}:{}/{}'".format(
                    self.config.get("database", "engine"),
                    self.config.get("amavis", "dbuser"),
                    self.config.get("amavis", "dbpassword"),
                    self.dbhost,
                    self.dbport,
                    self.config.get("amavis", "dbname")
                )
            ]
        dkim_view = (
            self.upgrade and self.opendkim_enabled and
            self.dbengine == "postgres"
        )
        if dkim_view:
            # Drop dkim view to prevent an error during migration (2.0)
            self.backend._exec_query("DROP VIEW IF EXISTS dkim", self.dbname)
        code, output = utils.exec_cmd(
            "bash -c '{} modoboa-admin.py deploy instance {}'".format(
                prefix, " ".join(args)),
            sudo_user=self.user, cwd=self.home_dir)
        output = output.decode()
        if code and previous_instance:
            shutil.rmtree(target, ignore_errors=True)
            os.rename(previous_instance, target)
        if dkim_view:
            # Also after a failed deployment: OpenDKIM cannot work without it
            self._restore_dkim_view()
        if code:
            raise utils.FatalError(output)
        match = re.search(
            r"^Initial password for \S+: (\S+)$", output, re.MULTILINE)
        if match:
            # In memory only, for run.py to display it once
            self.config.set("modoboa", "admin_password", match.group(1))
        if previous_instance:
            self._restore_media(previous_instance, target)
        self._allow_autoconfig_hosts(target)
        self._protect_secrets(target, previous_instance)

    def _restore_dkim_view(self):
        """Create again the view dropped before the migrations."""
        code, output = self.backend.load_sql_file(
            self.dbname, self.dbuser, self.dbpasswd,
            # The SQL file belongs to the opendkim script
            os.path.join(
                os.path.dirname(__file__), "files", "opendkim",
                "dkim_view_{}.sql".format(self.dbengine))
        )
        if code:
            raise utils.FatalError(
                "Failed to restore the dkim view used by OpenDKIM: {}"
                .format(output.decode()))
        self.backend.grant_right_on_table(
            self.dbname, "dkim", self.config.get("opendkim", "dbuser"),
            "SELECT"
        )

    def _restore_media(self, previous_instance, target):
        """Files uploaded by users do not come with a new instance."""
        media_dir = os.path.join(previous_instance, "media")
        if not os.path.isdir(media_dir):
            return
        target_dir = os.path.join(target, "media")
        shutil.copytree(media_dir, target_dir, dirs_exist_ok=True)
        utils.exec_or_fail(
            f"chown -R {self.user}:{self.user} {target_dir}",
            "Failed to reset media permissions",
        )

    def _protect_secrets(self, *instances):
        """Only Modoboa and its workers may read the instance secrets."""
        utils.exec_or_fail(
            f"groupadd -f {SECRETS_GROUP}", "Failed to create secrets group")
        system.add_user_to_group(self.user, SECRETS_GROUP)
        for instance in filter(None, instances):
            for name in [".env", "instance/settings.py"]:
                self.protect_file(
                    os.path.join(instance, name), SECRETS_GROUP)

    def _allow_autoconfig_hosts(self, target):
        """Let Django answer to mail client auto-configuration requests."""
        settings_file = os.path.join(target, "instance", "settings.py")
        if not os.path.exists(settings_file):
            return
        domain = self.config.get("general", "domain")
        hostname_line = "    '{}',\n".format(
            self.config.get("general", "hostname"))
        extra_lines = "".join(
            "    '{}.{}',\n".format(prefix, domain)
            for prefix in ["autoconfig", "autodiscover"])
        with open(settings_file) as fp:
            content = fp.read()
        with open(settings_file, "w") as fp:
            fp.write(content.replace(
                hostname_line, hostname_line + extra_lines, 1))

    def setup_database(self):
        """Additional config."""
        super().setup_database()
        if not self.amavis_enabled:
            return
        self.backend.grant_access(
            self.config.get("amavis", "dbname"), self.dbuser)

    def setup_user(self):
        super().setup_user()
        self._setup_venv()

    def get_config_files(self):
        """Return appropriate path."""
        config_files = super().get_config_files()
        # Add RQ workers if needed
        if self.modoboa_2_2_or_greater:
            config_files = config_files + [
                "supervisor-rq-dkim=/etc/supervisor/conf.d/modoboa-dkim-worker.conf",
                "supervisor-rq-base=/etc/supervisor/conf.d/modoboa-base-worker.conf",
                "supervisor-rq-dovecot=/etc/supervisor/conf.d/modoboa-dovecot-worker.conf",
                "supervisor-rq-privileged=/etc/supervisor/conf.d/modoboa-privileged-worker.conf",
                "supervisor-rq-scheduler=/etc/supervisor/conf.d/rq-scheduler.conf",
            ]
        return config_files

    def get_template_context(self):
        """Additional variables."""
        context = super(Modoboa, self).get_template_context()
        random_hour = random.randint(0, 6)
        self.dkim_cron_enabled = (not self.modoboa_2_2_or_greater and
                                  self.opendkim_enabled)
        context.update({
            "sudo_user": context["user"],
            "dovecot_mailboxes_owner": (
                self.config.get("dovecot", "mailboxes_owner")),
            "opendkim_user": self.config.get("opendkim", "user"),
            "dkim_user": "_rspamd" if self.rspamd_enabled else self.config.get("opendkim", "user"),
            "minutes": random.randint(1, 59),
            "hours": f"{random_hour},{random_hour+12}",
            "modoboa_2_2_or_greater": "" if self.modoboa_2_2_or_greater else "#",
            "dkim_cron_enabled": "" if self.dkim_cron_enabled else "#"
        })
        return context

    def apply_settings(self):
        """Configure modoboa."""
        rrd_root_dir = os.path.join(self.home_dir, "rrdfiles")
        pdf_storage_dir = os.path.join(self.home_dir, "pdfcredentials")
        webmail_media_dir = os.path.join(
            self.instance_path, "media", "webmail")
        pw = pwd.getpwnam(self.user)
        for d in [rrd_root_dir, pdf_storage_dir, webmail_media_dir]:
            utils.mkdir_safe(d, stat.S_IRWXU | stat.S_IRWXG, pw[2], pw[3])
        if self.archive_path:
            # Settings come from the restored database
            return
        settings = {
            "admin": {
                "handle_mailboxes": True,
                "account_auto_removal": True
            },
            "maillog": {
                "rrd_rootdir": rrd_root_dir,
            },
            "pdfcredentials": {
                "storage_dir": pdf_storage_dir
            },
            "calendars": {
                "server_location": "https://{}/radicale/".format(
                    self.config.get("general", "hostname")),
                "rights_file_path": "{}/rights".format(
                    self.config.get("radicale", "config_dir"))
            }
        }
        for path in ["/var/log/maillog", "/var/log/mail.log"]:
            if os.path.exists(path):
                settings["maillog"]["logfile"] = path
        if self.config.getboolean("opendkim", "enabled"):
            settings["admin"]["dkim_keys_storage_dir"] = (
                self.config.get("opendkim", "keys_storage_dir"))

        if self.rspamd_enabled:
            settings["admin"]["dkim_keys_storage_dir"] = (
                self.config.get("rspamd", "dkim_keys_storage_dir"))
            settings["rspamd"] = {
                "key_map_path": self.config.get("rspamd", "key_map_path"),
                "selector_map_path": self.config.get("rspamd", "selector_map_path")
            }
        if self.config.getboolean("amavis", "enabled"):
            settings["amavis"] = {
                "am_pdp_mode": "inet",
            }

        settings = json.dumps(settings)
        query = (
            "UPDATE core_localconfig SET _parameters='{}'"
            .format(settings)
        )
        self.backend._exec_query(
            query, self.dbname, self.dbuser, self.dbpasswd)

    def post_run(self):
        """Additional tasks."""
        self._deploy_instance()
        if not self.upgrade:
            self.apply_settings()

        # Restart supervisor
        system.enable_service("supervisor")
        utils.exec_cmd("service supervisor stop")
        utils.exec_cmd("service supervisor start")
