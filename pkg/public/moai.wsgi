# moai (OAI-PMH) for yoda-public, run by `yoda-admin public run` under mod_wsgi-express.
# Its configuration is rendered by yoda-admin from /etc/yoda/yoda.yml.
import configparser

from logging.config import fileConfig
from paste.deploy import loadapp

CONFIG = "/etc/yoda/generated/public/settings.ini"
try:
    fileConfig(CONFIG)
except (configparser.NoSectionError, KeyError):
    pass    # no logging sections: log to the server's error log
application = loadapp("config:" + CONFIG)
