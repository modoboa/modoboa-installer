##
## Last IMAP/POP3 login of each user, shown by Modoboa
##

dict {
  last_login = %{db_driver}:/etc/dovecot/dovecot-dict-sql.conf.ext
}

# Not for LMTP or doveadm: deliveries are not logins. Must be loaded
# before 20-imap.conf, like 15-acl.conf.
protocol imap {
  mail_plugins = $mail_plugins last_login
}
protocol pop3 {
  mail_plugins = $mail_plugins last_login
}

plugin {
  last_login_dict = proxy::last_login
  # The address is not last: dict-sql would not match it when empty
  last_login_key = last-login/%%s/%%r/%%u
}
