##
## Last IMAP/POP3 login of each user, shown by Modoboa
##

# Not for LMTP or doveadm: deliveries are not logins
protocol imap {
  mail_plugins {
    last_login = yes
  }
}
protocol pop3 {
  mail_plugins {
    last_login = yes
  }
}

last_login {
  dict proxy {
    name = last_login
  }
}
# The address is not last: dict-sql would not match it when empty
last_login_key = last-login/%%{service}/%%{remote_ip}/%%{user}
