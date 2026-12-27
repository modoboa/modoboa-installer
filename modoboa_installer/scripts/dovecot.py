"""Dovecot related tools."""

import glob
import os
import pwd
import shutil
import stat

from .. import database
from .. import package
from .. import system
from .. import utils

from . import base
from .modoboa import SECRETS_GROUP


def _copy_mail_file(src, dst):
    """Copy a mailbox file, keeping the active Sieve script a link."""
    if os.path.basename(src) == ".dovecot.sieve" and os.path.islink(src):
        try:
            os.symlink(os.readlink(src), dst)
            return dst
        except OSError:
            # The backup filesystem may not support links (CIFS, FAT...):
            # Pigeonhole still runs the script as a plain file
            pass
    return shutil.copy2(src, dst)


def _dangling_links(directory, names):
    """Links pointing to nothing worth saving.

    copytree's ignore_dangling_symlinks resolves relative links from the
    current directory, so it would also skip the active Sieve script.
    """
    return [
        name for name in names
        if not os.path.exists(os.path.join(directory, name))
    ]


class Dovecot(base.Installer):
    """Dovecot installer."""

    appname = "dovecot"
    packages = [
        "dovecot-imapd",
        "dovecot-lmtpd",
        "dovecot-managesieved",
        "dovecot-sieve",
    ]
    per_version_config_files = {
        "2.3": [
            "dovecot.conf",
            "dovecot-dict-sql.conf.ext",
            "conf.d/10-ssl.conf",
            "conf.d/10-master.conf",
            "conf.d/20-lmtp.conf",
            "conf.d/10-ssl-keys.try",
            "conf.d/dovecot-oauth2.conf.ext",
        ],
        "2.4": [
            "dovecot.conf",
            "conf.d/10-mail.conf",
            "conf.d/10-master.conf",
            "conf.d/10-ssl.conf",
            "conf.d/10-ssl-keys.try",
            "conf.d/15-mailboxes.conf",
            "conf.d/20-lmtp.conf",
            "conf.d/auth-oauth2.conf.ext",
        ],
    }
    with_user = True

    @property
    def version(self) -> str:
        if not hasattr(self, "_version"):
            self._version = package.backend.get_installed_version("dovecot-core")[:3]
        return self._version

    @property
    def move_spam_to_junk(self) -> bool:
        """Move messages flagged as spam to the Junk folder."""
        return self.config.getboolean("dovecot", "move_spam_to_junk")

    @property
    def learn_from_imap(self) -> bool:
        """Feed rspamd with messages moved to/from Junk by users."""
        return (
            self.config.getboolean("rspamd", "enabled") and
            self.config.getboolean("rspamd", "learn_from_imap")
        )

    @property
    def sharing_enabled(self) -> bool:
        """Let users share their folders (IMAP ACL)."""
        if not hasattr(self, "_sharing_enabled"):
            self._sharing_enabled = self.config.getboolean(
                "dovecot", "enable_sharing", fallback=False)
            # The sharing dictionary lives in tables created by Modoboa 2.12
            if self._sharing_enabled and not self.modoboa_version_at_least(2, 12):
                utils.printcolor(
                    "Folder sharing requires Modoboa >= 2.12, skipping",
                    utils.YELLOW)
                self._sharing_enabled = False
        return self._sharing_enabled

    @property
    def quota_warnings(self) -> bool:
        """Warn users by email when their mailbox is almost full."""
        return self.config.getboolean(
            "dovecot", "quota_warnings", fallback=False)

    @property
    def last_login_plugin(self) -> bool:
        """Dovecot writes the last logins to a table of Modoboa >= 2.14.1."""
        if not hasattr(self, "_last_login_plugin"):
            self._last_login_plugin = self.modoboa_version_at_least(2, 14, 1)
        return self._last_login_plugin

    def setup_user(self):
        """Setup mailbox user."""
        super().setup_user()
        self.mailboxes_owner = self.app_config["mailboxes_owner"]
        system.create_user(self.mailboxes_owner, self.home_dir)

    def _get_config_files_for_version(self, version: str) -> list[str]:
        files = list(self.per_version_config_files[version])
        if version == "2.4":
            files += [
                f"conf.d/auth-sql-{self.dbengine}.conf.ext=conf.d/auth-sql.conf.ext",
                f"conf.d/auth-master-{self.dbengine}.conf.ext=conf.d/auth-master.conf.ext",
                f"conf.d/30-dict-server-{self.dbengine}.conf=conf.d/30-dict-server.conf",
            ]
        else:
            files += [
                f"dovecot-sql-{self.dbengine}.conf.ext=dovecot-sql.conf.ext",
                f"dovecot-sql-master-{self.dbengine}.conf.ext=dovecot-sql-master.conf.ext",
            ]
        result = []
        for path in files:
            if "=" not in path:
                result.append(f"{version}/{path}={path}")
            else:
                src, dst = path.split("=")
                result.append(f"{version}/{src}={dst}")
        return result

    def get_config_files(self) -> list[str]:
        """Additional config files."""
        _config_files = self._get_config_files_for_version(self.version)
        if self.last_login_plugin:
            _config_files.append(
                f"{self.version}/conf.d/15-last-login.conf=conf.d/15-last-login.conf"
            )
        else:
            _config_files.append(
                f"postlogin-{self.dbengine}.sh=/usr/local/bin/postlogin.sh"
            )
        # Always needed: it also holds the location of users' Sieve scripts
        _config_files.append(
            f"{self.version}/conf.d/90-sieve.conf=conf.d/90-sieve.conf"
        )
        if self.move_spam_to_junk:
            _config_files.append(
                "custom_after_sieve/spam-to-junk.sieve=conf.d/custom_after_sieve/spam-to-junk.sieve"
            )
        if self.learn_from_imap:
            _config_files += [
                f"{self.version}/conf.d/95-imapsieve.conf=conf.d/95-imapsieve.conf",
                "sieve/report-spam.sieve=sieve/report-spam.sieve",
                "sieve/report-ham.sieve=sieve/report-ham.sieve",
            ]
        if self.sharing_enabled:
            _config_files.append(
                f"{self.version}/conf.d/15-acl.conf=conf.d/15-acl.conf"
            )
        if self.quota_warnings:
            _config_files.append(
                f"{self.version}/conf.d/91-quota-warning.conf=conf.d/91-quota-warning.conf"
            )

        return _config_files

    def get_packages(self):
        """Additional packages."""
        packages = ["dovecot-{}".format(self.db_driver)]
        if "pop3" in self.config.get("dovecot", "extra_protocols"):
            packages += ["dovecot-pop3d"]
        packages += super().get_packages()
        backports_codename = getattr(self, "backports_codename", None)
        if backports_codename:
            packages = [
                f"{package}/{backports_codename}-backports" for package in packages
            ]
        return packages

    def install_packages(self):
        """Preconfigure Dovecot if needed."""
        name, version = utils.dist_info()
        name = name.lower()
        if name.startswith("debian") and version.startswith("12"):
            package.backend.enable_backports("bookworm")
            self.backports_codename = "bookworm"
        package.backend.preconfigure(
            "dovecot-core", "create-ssl-cert", "boolean", "false"
        )
        super().install_packages()

    def get_template_context(self):
        """Additional variables."""
        context = super().get_template_context()
        pw_mailbox = pwd.getpwnam(self.mailboxes_owner)

        oauth2_client_id, oauth2_client_secret = utils.create_oauth2_app(
            "Dovecot",
            "dovecot",
            self.config.get("dovecot", "oauth2_client_secret"),
            self.config
        )
        hostname = self.config.get("general", "hostname")
        oauth2_introspection_url = (
            f"https://{oauth2_client_id}:{oauth2_client_secret}"
            f"@{hostname}/api/o/introspect/"
        )

        context.update(
            {
                "db_driver": self.db_driver,
                "mailboxes_owner_uid": pw_mailbox[2],
                "mailboxes_owner_gid": pw_mailbox[3],
                "mailbox_owner": self.mailboxes_owner,
                "modoboa_user": self.config.get("modoboa", "user"),
                "modoboa_dbname": self.config.get("modoboa", "dbname"),
                "modoboa_dbuser": self.config.get("modoboa", "dbuser"),
                "modoboa_dbpassword": self.config.get("modoboa", "dbpassword"),
                "modoboa_dbcredentials": self.db_credentials_path,
                "modoboa_2_2_or_greater": "" if self.modoboa_2_2_or_greater else "#",
                "not_modoboa_2_2_or_greater": (
                    "" if not self.modoboa_2_2_or_greater else "#"
                ),
                "do_move_spam_to_junk": (
                    "" if self.move_spam_to_junk else "#"
                ),
                "oauth2_introspection_url": oauth2_introspection_url,
                "radicale_user": self.config.get("radicale", "user"),
                "postlogin_comment": "#" if self.last_login_plugin else "",
                "self_signed_comment": (
                    "" if self.config.get("certificate", "type") == "self-signed"
                    else "#"
                ),
            }
        )
        return context

    def install_config_files(self):
        """Create sieve dir if needed."""
        if self.move_spam_to_junk:
            utils.mkdir_safe(
                f"{self.config_dir}/conf.d/custom_after_sieve",
                stat.S_IRWXU
                | stat.S_IRGRP
                | stat.S_IXGRP
                | stat.S_IROTH
                | stat.S_IXOTH,
                0,
                0,
            )
        if self.learn_from_imap:
            utils.mkdir_safe(
                f"{self.config_dir}/sieve",
                stat.S_IRWXU
                | stat.S_IRGRP
                | stat.S_IXGRP
                | stat.S_IROTH
                | stat.S_IXOTH,
                0,
                0,
            )
        super().install_config_files()

    def _protect_secrets(self):
        """Restrict access to the files holding secrets."""
        if self.version == "2.3":
            # Read at runtime by the auth and dict services
            group = self.app_config["user"]
            files = [
                "dovecot-sql.conf.ext",
                "dovecot-sql-master.conf.ext",
                "dovecot-dict-sql.conf.ext",
                "conf.d/dovecot-oauth2.conf.ext",
            ]
        else:
            # Part of the main configuration: services get it from the
            # master process but doveadm reads it, as the mailboxes owner
            group = self.mailboxes_owner
            files = [
                "conf.d/auth-sql.conf.ext",
                "conf.d/auth-master.conf.ext",
                "conf.d/auth-oauth2.conf.ext",
                "conf.d/30-dict-server.conf",
            ]
        for fname in files:
            self.protect_file(os.path.join(self.config_dir, fname), group)

    @property
    def db_credentials_path(self):
        """File holding the password used by the postlogin script."""
        return os.path.join(self.config.get("modoboa", "home_dir"),
                            self.backend.credentials_file)

    def _install_db_credentials(self):
        """Let the postlogin script reach the database, even remote."""
        path = self.backend.write_credentials_file(
            self.config.get("modoboa", "home_dir"),
            self.config.get("modoboa", "dbname"),
            self.config.get("modoboa", "dbuser"),
            self.config.get("modoboa", "dbpassword"))
        user = self.config.get("modoboa", "user")
        # Both clients ignore it unless only its owner can read it
        self.protect_file(path, user, 0o600, owner=user)

    def post_run(self):
        """Additional tasks."""
        if self.version == "2.3" and self.dbengine == "postgres":
            dbname = self.config.get("modoboa", "dbname")
            dbuser = self.config.get("modoboa", "dbuser")
            dbpassword = self.config.get("modoboa", "dbpassword")
            backend = database.get_backend(self.config)
            backend.load_sql_file(
                dbname,
                dbuser,
                dbpassword,
                self.get_file_path("install_modoboa_postgres_trigger.sql"),
            )
            backend.load_sql_file(
                dbname,
                dbuser,
                dbpassword,
                self.get_file_path("fix_modoboa_postgres_schema.sql"),
            )
        for f in glob.glob(f"{self.get_file_path(f'{self.version}/conf.d')}/*"):
            if os.path.isfile(f) and not f.endswith(".tpl"):
                utils.copy_file(f, "{}/conf.d".format(self.config_dir))
        if self.last_login_plugin:
            # Left by a previous run: the credentials hold the password
            for path in ["/usr/local/bin/postlogin.sh", self.db_credentials_path]:
                if os.path.isfile(path):
                    os.remove(path)
        else:
            utils.exec_cmd("chmod +x /usr/local/bin/postlogin.sh")
            self._install_db_credentials()
        # Only root should have read access to the 10-ssl-keys.try
        # See https://github.com/modoboa/modoboa/issues/2570
        utils.exec_cmd("chmod 600 /etc/dovecot/conf.d/10-ssl-keys.try")
        self._protect_secrets()
        # Add mailboxes user to dovecot group for modoboa mailbox commands.
        # See https://github.com/modoboa/modoboa/issues/2157.
        if self.move_spam_to_junk:
            # Compile sieve script
            sieve_file = (
                f"{self.config_dir}/conf.d/custom_after_sieve/spam-to-junk.sieve"
            )
            utils.exec_cmd(f"/usr/bin/sievec {sieve_file}")
        imapsieve_conf = f"{self.config_dir}/conf.d/95-imapsieve.conf"
        if self.learn_from_imap:
            sieve_dir = f"{self.config_dir}/sieve"
            # Copied as is (not rendered) to keep the shebang on first line
            for script in ["rspamd-learn-spam.sh", "rspamd-learn-ham.sh"]:
                utils.copy_file(self.get_file_path(f"sieve/{script}"), sieve_dir)
                utils.exec_cmd(f"chmod 755 {sieve_dir}/{script}")
            # sievec does not load sieve_plugins and compiles scripts as
            # personal ones, so plugins and global extensions are forced
            for script in ["report-spam.sieve", "report-ham.sieve"]:
                utils.exec_cmd(
                    "/usr/bin/sievec -P sieve_imapsieve -P sieve_extprograms "
                    f"-x +vnd.dovecot.pipe {sieve_dir}/{script}"
                )
        elif os.path.isfile(imapsieve_conf):
            # Learning has been disabled since a previous run
            os.remove(imapsieve_conf)
        acl_conf = f"{self.config_dir}/conf.d/15-acl.conf"
        if not self.sharing_enabled and os.path.isfile(acl_conf):
            # Sharing has been disabled since a previous run
            os.remove(acl_conf)
        last_login_conf = f"{self.config_dir}/conf.d/15-last-login.conf"
        if not self.last_login_plugin and os.path.isfile(last_login_conf):
            # Modoboa has been downgraded since a previous run
            os.remove(last_login_conf)
        quota_script = "/usr/local/bin/quota-warning.sh"
        if self.quota_warnings:
            # Copied as is (not rendered) to keep the shebang on first line
            utils.copy_file(self.get_file_path("quota-warning.sh"), quota_script)
            utils.exec_cmd(f"chmod 755 {quota_script}")
        else:
            # Warnings may have been disabled since a previous run
            for path in [f"{self.config_dir}/conf.d/91-quota-warning.conf",
                         quota_script]:
                if os.path.isfile(path):
                    os.remove(path)
        system.add_user_to_group(self.mailboxes_owner, "dovecot")
        # Runs a Modoboa worker
        system.add_user_to_group(self.mailboxes_owner, SECRETS_GROUP)

    def restart_daemon(self):
        """Restart daemon process.

        Note: we don't capture output and manually redirect stdout to
        /dev/null since this command may hang depending on the process
        being restarted (dovecot for example)...

        """
        code, output = utils.exec_cmd("service dovecot status")
        action = "start" if code else "restart"
        utils.exec_cmd(
            "service {} {} > /dev/null 2>&1".format(self.appname, action),
            capture_output=False,
        )
        system.enable_service(self.get_daemon_name())

    def backup(self, path):
        """Backup emails."""
        home_dir = self.config.get("dovecot", "home_dir")
        utils.printcolor("Backing up mails", utils.MAGENTA)
        if not os.path.exists(home_dir) or os.path.isfile(home_dir):
            utils.error(
                "Error backing up emails, provided path "
                f" ({home_dir}) seems not right..."
            )
            return

        dst = os.path.join(path, "mails/")
        if os.path.exists(dst):
            shutil.rmtree(dst)
        # Follow links (a domain may live on another disk)
        shutil.copytree(home_dir, dst, ignore=_dangling_links,
                        copy_function=_copy_mail_file)
        utils.success("Mail backup complete!")

    def restore(self):
        """Restore emails."""
        home_dir = self.config.get("dovecot", "home_dir")
        mail_dir = os.path.join(self.archive_path, "mails/")
        # mails/ is absent from --no-mail backups
        if os.path.isdir(mail_dir) and os.listdir(mail_dir):
            utils.success("Copying mail backup over dovecot directory.")
            if os.path.exists(home_dir):
                shutil.rmtree(home_dir)
            shutil.copytree(mail_dir, home_dir, symlinks=True)
            # Resetting permission for vmail
            utils.exec_or_fail(
                f"chown -hR {self.mailboxes_owner}:{self.mailboxes_owner} "
                f"{home_dir}",
                "Failed to reset mailbox permissions",
            )
        else:
            utils.printcolor(
                "It seems that emails were not backed up, skipping restoration.",
                utils.MAGENTA,
            )
