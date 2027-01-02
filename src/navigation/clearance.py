"""Predict contact on each forward pulse directly from the current terrain votes."""
import cv2 as cv
import numpy as np

from src.navigation.horizon import LIVE_PATH, LIVE_WALK
from src.navigation.temporal import rotate
from src.navigation.terrain import BLOCKED


_FIRST = slice(None, None, len(LIVE_PATH)//len(LIVE_WALK))
_PULSE = LIVE_PATH[_FIRST, 0]
_X = np.linspace(-.85, .85, 18, dtype=np.float32)
_Y = np.linspace(.015, 1.05, 10, dtype=np.float32)
INPUTS = _X.size*_Y.size+4
HIDDEN = 24
SIZE = (INPUTS+1)*HIDDEN+HIDDEN+1


def displacements(lead, running):
    delay = np.array([0., .14*1.4*running], np.float32)
    return rotate(_PULSE+delay, lead)


def features(votes, camera, lead, running):
    # Preserve vertical faces, including those whose base the avatar hides.
    # Ground materials and target bearing are deliberately absent.
    x, y = camera.pixel(_X[None, :], _Y[:, None])
    face = cv.blur(votes[..., BLOCKED], (9, 7))
    patch = cv.remap(face, x/8., np.broadcast_to(y, x.shape)/8., cv.INTER_LINEAR)
    endpoints = displacements(lead, running)
    rows = np.empty((len(endpoints), INPUTS), np.float32)
    rows[:, :-4] = patch.ravel()
    rows[:, -4:-2] = endpoints
    rows[:, -2] = lead/35.
    rows[:, -1] = running
    return rows


def unpack(params):
    first = params[:INPUTS*HIDDEN].reshape(INPUTS, HIDDEN)
    bias, second = params[INPUTS*HIDDEN:-1].reshape(2, HIDDEN)
    return first, bias, second, params[-1]


def forward(rows, params):
    first, bias, second, intercept = unpack(params)
    hidden = np.maximum(rows @ first + bias, 0.)
    logits = hidden @ second + intercept
    return hidden, 1./(1.+np.exp(-np.clip(logits, -35., 35.)))


def risk(votes, camera, lead, running, params):
    _, probability = forward(features(votes, camera, lead, running), params)
    return probability*LIVE_WALK
