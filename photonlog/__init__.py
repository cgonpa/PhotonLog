"""PhotonLog: the imaging database for Seestar nights, stacks and processed images.

core/     what everything shares: paths, catalog, sites, ephemerides, FITS headers, galactic coordinates
library/  the scan of the raw and processed folders, stack receipts, plate solving and crops
web/      the local server, the page and the Universe view
cards/    the Instagram cards (renderer, CLI, and the Cards panel's backend)
"""

__version__ = "0.2.0"
