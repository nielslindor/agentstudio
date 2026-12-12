#!/bin/sh
set -eu
git --version
python -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11 or newer required"'
python -m studio doctor
