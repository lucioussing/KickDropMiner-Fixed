import os
import sys
from core.logger import APP_DIR, setup_crash_logging, install_qt_message_handler

logger = setup_crash_logging('KickDropMiner')
try:
    os.chdir(APP_DIR)
except Exception as exc:
    logger.warning('Could not chdir to %s: %s', APP_DIR, exc)

from PyQt6.QtWidgets import QApplication
from ui.main_window import MainWindow


if __name__ == '__main__':
    install_qt_message_handler()
    try:
        app = QApplication(sys.argv)
        app.setApplicationName('Kick Drop Miner')
        window = MainWindow()
        window.show()
        code = app.exec()
        logger.info('Application exited normally with code %s', code)
        sys.exit(code)
    except Exception:
        logger.exception('Fatal error in main()')
        raise
