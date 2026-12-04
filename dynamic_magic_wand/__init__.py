from krita import Krita, DockWidgetFactory, DockWidgetFactoryBase
from .wand import Panel, WandAction, PANEL_ID

app = Krita.instance()
app.addDockWidgetFactory(DockWidgetFactory(PANEL_ID, DockWidgetFactoryBase.DockRight, Panel))
app.addExtension(WandAction(app))
