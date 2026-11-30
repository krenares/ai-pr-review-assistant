"""Remove OAuth bearer-code queries from Uvicorn access logs before formatting."""
import logging
from urllib.parse import unquote

class OAuthAccessFilter(logging.Filter):
    def filter(self,record):
        if isinstance(record.args,tuple) and len(record.args)==5:
            client,method,target,version,status=record.args
            if isinstance(target,str) and '/api/github/oauth/callback' in unquote(target.partition('?')[0]):
                record.args=(client,method,'/api/github/oauth/callback',version,status)
        return True

def install_oauth_log_redaction():
    logger=logging.getLogger('uvicorn.access')
    if not any(isinstance(f,OAuthAccessFilter) for f in logger.filters):
        logger.addFilter(OAuthAccessFilter())
