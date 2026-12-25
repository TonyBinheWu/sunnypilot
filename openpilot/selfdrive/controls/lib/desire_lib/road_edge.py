"""No lane change towards a side that ends in a road edge instead of another lane.

The rule and its limits are from sunnypilot's RoadEdgeLaneChangeController (relc.py, MIT License, rav4kumar and contributors). It is for the
small model on the device. The large models judge the side by themselves.
"""
from openpilot.common.realtime import DT_MDL

LANE_PROB = .2       # the outer lane line is seen no better than this
EDGE_STD = .65       # m, the edge is seen at least this well
EDGE_ROOM = 3.7      # m from our side to the edge, a lane fits into more
HALF_WIDTH = 1.08    # m
CONFIRM = 1.0        # s
RELEASE = .3         # s


class RoadEdge:
  def __init__(self):
    self.blocked = False
    self.seen = self.clear = 0.

  def update(self, enabled, lane_prob, edge_std, edge_y):
    if not enabled:
      self.__init__()
      return False
    if lane_prob < LANE_PROB and 0 <= edge_std < EDGE_STD and abs(edge_y) - HALF_WIDTH < EDGE_ROOM:
      self.seen, self.clear = min(self.seen + DT_MDL, CONFIRM + RELEASE), 0.
      self.blocked |= self.seen > CONFIRM
    else:
      self.clear += DT_MDL
      if self.clear > RELEASE:
        self.seen, self.blocked = 0., False
    return self.blocked
