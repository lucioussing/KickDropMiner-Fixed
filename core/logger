import faulthandler
import logging
import os
import sys
import threading
import traceback

if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LOG_FILE = os.path.join(APP_DIR, 'crash.log')

_initialized = False
_fault_fh = None


class _FlushingFileHandler(logging.FileHandler):
    def emit(self, record):
        super().emit(record)
        self.flush()


def get_logger(name: str = 'KickDropMiner') -> logging.Logger:
    return logging.getLogger(name)


def setup_crash_logging(component: str = 'KickDropMiner') -> logging.Logger:
    """Configure persistent file logging, exception hooks, and faulthandler."""
    global _initialized, _fault_fh
    logger = logging.getLogger('KickDropMiner')
    if _initialized:
        return logger

    os.makedirs(APP_DIR, exist_ok=True)
    logger.setLevel(logging.DEBUG)

    handler = _FlushingFileHandler(LOG_FILE, mode='a', encoding='utf-8')
    handler.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        '%(asctime)s [%(levelname)s] [%(threadName)s] %(name)s: %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    # Enable faulthandler for C-level crashes / aborts (curl_cffi, PyQt6)
    try:
        _fault_fh = open(LOG_FILE, 'a', encoding='utf-8', buffering=1)
        faulthandler.enable(file=_fault_fh, all_threads=True)
    except Exception as exc:
        logger.warning('Failed to enable faulthandler: %s', exc)

    def _sys_excepthook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        tb_text = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
        logger.critical('Uncaught main-thread exception:\n%s', tb_text)

    def _threading_excepthook(args):
        tb_text = ''.join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        )
        tname = getattr(args.thread, 'name', 'unknown')
        logger.critical('Uncaught thread exception in %s:\n%s', tname, tb_text)

    sys.excepthook = _sys_excepthook
    threading.excepthook = _threading_excepthook

    _initialized = True
    logger.info('=' * 60)
    logger.info('Starting %s (frozen=%s, app_dir=%s)', component, getattr(sys, 'frozen', False), APP_DIR)
    return logger


def install_qt_message_handler():
    """Forward Qt warnings / critical / fatal messages into crash.log."""
    logger = get_logger('Qt')
    try:
        from PyQt6.QtCore import QtMsgType, qInstallMessageHandler

        def _qt_handler(mode, context, message):
            if mode == QtMsgType.QtDebugMsg:
                logger.debug('%s', message)
            elif mode == QtMsgType.QtInfoMsg:
                logger.info('%s', message)
            elif mode == QtMsgType.QtWarningMsg:
                logger.warning('%s', message)
            elif mode == QtMsgType.QtCriticalMsg:
                logger.error('%s', message)
            elif mode == QtMsgType.QtFatalMsg:
                logger.critical('QT FATAL: %s', message)

        qInstallMessageHandler(_qt_handler)
    except Exception as exc:
        logger.warning('Could not install Qt message handler: %s', exc)
