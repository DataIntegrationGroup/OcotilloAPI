# ===============================================================================
# Copyright 2026 ross
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ===============================================================================
"""The logger every data migration and the runner write to.

Replaces ``transfers.logger``, which belongs to the deprecated transfer layer
and opens a log file under ``transfers/logs/`` as an import side effect.
Records propagate to the root logger, so ``transfers.logger``'s handlers (still
installed by older migrations that import it) and pytest's ``caplog`` both see
them.
"""

from __future__ import annotations

import logging
import sys

logger = logging.getLogger("data_migrations")
logger.setLevel(logging.INFO)


def ensure_logging() -> None:
    """Send INFO records to stdout when nothing else has configured logging.

    Called by the runner before a migration runs. A no-op once the root logger
    has a handler (``transfers.logger``, pytest, or the caller's own setup), so
    lines are never printed twice.
    """
    if logging.getLogger().handlers:
        return
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)-8s] %(message)s",
        stream=sys.stdout,
    )


# ============= EOF =============================================
