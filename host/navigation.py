"""Encoder navigation for the private KlipperScreen GTK session."""
import os, sys, socket, time, struct

SIDE_KEYS=("back","home","printer_select","shortcut","estop","shutdown")

def role(choice):
    return choice[2] if choice and len(choice)>2 else "panel"

class Selector:
    def __init__(self):
        self.pos=self.short=self.long=self.errors=0
        self.token=0
        self.slot=0
        self.selected=None
        self.context=None
        self.arm=None
        self.resume=None
        self.until=0
        self.earliest=0
        self.reason=""

    def reset(self):
        self.token=self.token%255+1
        self.arm=None

    def feed(self,packet,context,choices,now):
        self.reason=""
        pos,short,long,token,errors=struct.unpack(">iBBBB",packet)
        delta=pos-self.pos
        taps,backs=(short-self.short)%256,(long-self.long)%256
        unstable=errors!=self.errors
        self.pos,self.short,self.long,self.errors=pos,short,long,errors
        changed=context!=self.context
        if changed:
            self.context=context
            self.selected=None
            self.slot=0
            if context and context[0]=="dropdown":
                self.slot=max(0,context[2])
            if context and context[0]=="main_menu" and self.resume in choices:
                self.slot=choices.index(self.resume)
            self.reset()
        if not context:
            return "pause"
        if unstable or taps+backs>1:
            self.reason="encoder" if unstable else "multiple"
            self.reset()
            return "cancel"
        if choices and self.selected in choices:
            self.slot=choices.index(self.selected)
        elif choices:
            self.slot%=len(choices)
        else:
            self.slot=0
        if not changed and delta and choices:
            self.slot=(self.slot+delta)%len(choices)
        current=choices[self.slot%len(choices)] if choices else None
        if changed or delta or self.selected!=current:
            if self.arm:self.reason="giro" if delta else "cambio"
            self.selected=current
            self.reset()
            return "focus"
        if self.arm and now>=self.until:
            self.reason="tiempo"
            self.reset()
            return "cancel"
        if not (taps or backs):return "idle"
        if token!=self.token:
            self.reason="anterior"
            self.reset()
            return "cancel"
        if backs:
            armed=bool(self.arm)
            self.reset()
            if context[0]=="dropdown":return "discard"
            if not armed and context[0]=="dialog":
                return "dismiss" if any(role(c)=="dismiss" for c in choices) else "idle"
            self.reason="pulsacion" if armed or context[0]=="main_menu" else ""
            return "cancel" if armed or context[0]=="main_menu" else "back"
        if current is None:return "idle"
        kind=role(current)
        if kind in ("combo","option"):
            self.reset()
            return "pick" if kind=="combo" else "commit"
        if kind=="dismiss":
            self.reset()
            return "dismiss"
        if ((context[0]=="main_menu" and kind=="panel") or
                kind in ("back","home","shortcut","printer_select")):
            if context[0]=="main_menu" and kind=="panel":self.resume=current
            self.reset()
            return "open"
        if self.arm==current:
            if now<self.earliest:return "idle"
            self.reset()
            return "activate"
        self.reset()
        self.arm=current
        self.earliest=now+.32
        self.until=now+4.0
        return "arm"

def children(widget):
    if isinstance(widget,Gtk.Container):
        for child in widget.get_children():
            yield child
            yield from children(child)

def inputs(root):
    # Skip the internal button when focusing a ComboBox.
    if isinstance(root,Gtk.Container):
        for child in root.get_children():
            if isinstance(child,(Gtk.ComboBox,Gtk.Button,Gtk.Switch)):
                yield child
            else:
                yield from inputs(child)

def ordered_choices(root,found,keys=None):
    ordered=[]
    for w in found:
        if not w.get_mapped() or not w.is_sensitive():continue
        xy=w.translate_coordinates(root,0,0)
        if not xy:continue
        x,y=xy
        if isinstance(w,Gtk.ComboBox):
            model=w.get_model()
            if model is None or not len(model):continue
            choice=(w,"","combo")
        else:
            label="|".join(t.get_text() for t in children(w) if isinstance(t,Gtk.Label))
            choice=(w,label,(keys or {}).get(w,"panel"))
        ordered.append((y,x,choice))
    ordered.sort(key=lambda t:(t[0],t[1]))
    return [entry[2] for entry in ordered]

def dialog_choices(dialog,stack):
    # GTK reserves these response IDs for cancel, no and close.
    safe=(Gtk.ResponseType.CANCEL,Gtk.ResponseType.NO,Gtk.ResponseType.CLOSE)
    buttons=list(inputs(dialog))
    area=dialog.get_action_area()
    if area:
        for button in area.get_children():
            if isinstance(button,Gtk.Button) and button not in buttons:
                buttons.append(button)
    keys={w:"dialog" for w in buttons}
    for response in safe:
        w=dialog.get_widget_for_response(response)
        if w is not None and w.get_mapped() and w.is_sensitive():
            if w not in buttons:buttons.append(w)
            keys[w]="dismiss"
            break
    choices=ordered_choices(dialog,buttons,keys)
    choices.sort(key=lambda c:role(c)!="dismiss")
    return ("dialog",stack,dialog),choices

def controls(win):
    stack=tuple(win._cur_panels)
    modals=[w for w in Gtk.Window.list_toplevels() if w!=win and w.get_visible() and w.get_modal()]
    if win.dialogs or modals:
        top=win.dialogs[-1] if win.dialogs else modals[0] if len(modals)==1 else None
        if (not isinstance(top,Gtk.Dialog) or not top.get_mapped() or
            any(w!=top and w not in win.dialogs for w in modals)):
            return None,[]
        return dialog_choices(top,stack)
    if not stack or stack[0] not in ("main_menu","job_status") or win.keyboard:
        return None,[]
    panel=win.panels[stack[-1]]
    root=panel.content
    found=[]
    if stack==("main_menu",):
        for entry in panel.items:
            key=next(iter(entry))
            info=entry[key]
            if info.get("method") not in (False,None,"","False"):continue
            button=panel.labels.get(key)
            if button is not None:found.append(button)
    else:
        found=inputs(root)
    choices=ordered_choices(root,found)
    base=win.base_panel
    if hasattr(base,"action_bar"):
        keys={base.control[k]:k for k in SIDE_KEYS if k in base.control}
        sidebar=[w for w in base.action_bar.get_children() if w in keys and isinstance(w,Gtk.Button)]
        choices.extend(ordered_choices(base.action_bar,sidebar,keys))
    return (stack[-1],stack,root),choices

def reveal(widget):
    parent=widget.get_parent()
    while parent:
        if isinstance(parent,Gtk.ScrolledWindow):
            pt=widget.translate_coordinates(parent,0,0)
            if pt:
                for adjustment,off,size in [(parent.get_vadjustment(),pt[1],widget.get_allocated_height()),
                                             (parent.get_hadjustment(),pt[0],widget.get_allocated_width())]:
                    start=adjustment.get_value()+off
                    adjustment.clamp_page(start,start+size)
        parent=parent.get_parent()

class Picker:
    """Only confirmation emits a changed signal in KlipperScreen."""
    def __init__(self,context,choice):
        self.origin=context
        self.choice=choice
        combo=choice[0]
        self.model=combo.get_model()
        self.active=combo.get_active()
        self.rows=self.snapshot()
        self.options=[(combo,i,"option") for i in range(len(self.rows))]
        self.context=("dropdown",combo,self.active)
        self.window=Gtk.Window(type=Gtk.WindowType.POPUP)
        self.window.set_accept_focus(False)
        self.window.set_transient_for(combo.get_toplevel())
        self.window.get_style_context().add_class("kobra-picker")
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=3)
        self.window.add(box)
        self.labels=[]
        for i in range(7):
            label=Gtk.Label(xalign=0.5 if i in (0,6) else 0)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(1)
            label.set_size_request(410,30 if i in (0,6) else 40)
            box.pack_start(label,False,False,0)
            self.labels.append(label)
        self.slot=None

    def snapshot(self):
        return tuple(tuple(row) for row in self.model)

    def valid(self,context,choices):
        w=self.choice[0]
        return (context==self.origin and self.choice in choices and
                w.get_model()==self.model and w.get_active()==self.active and
                self.rows==self.snapshot())

    def show(self,slot):
        if self.slot==slot:return
        self.slot=slot
        count=len(self.rows)
        start=max(0,min(slot-2,count-5))
        self.labels[0].set_text(f"Options    {slot+1} / {count}")
        self.labels[-1].set_text("Press to select   ·   Hold for Home")
        # ComboBoxText and calibration use column 0. ComboBoxPlus models
        # use two columns (value, display text).
        col=0 if isinstance(self.choice[0],Gtk.ComboBoxText) or len(self.rows[0])==1 else 1
        for i,label in enumerate(self.labels[1:-1],start):
            style=label.get_style_context()
            style.remove_class("kobra-current")
            if i==slot:style.add_class("kobra-current")
            mark="✓" if i==self.active else "  "
            label.set_text(f"  {mark}   {self.rows[i][col]}" if i<count else "")
            label.set_visible(i<count)
        if not self.window.get_visible():
            self.window.show_all()
            for label in self.labels[1+count:6]:label.hide()
            size=self.window.get_preferred_size()[1]
            self.window.move(max(0,(480-size.width)//2),max(0,(360-size.height)//2))

class Bridge:
    def __init__(self,pipe):
        self.pipe=pipe
        self.ctrl=Selector()
        self.paint=None
        self.picker=None
        self.lista=None
        self.fast=False
        self.virtual_screen=None
        self.closing_saver=False
        self.has_light=False
        self.last_job=None
        self.alert=False
        self.notice=None
        if __name__=="__main__" and os.path.isfile(os.path.join(os.path.dirname(__file__),"compact_ui.py")):
            from compact_ui import ListView
            self.lista=ListView()
        self.css=Gtk.CssProvider()
        self.css.load_from_data(b"""
        .kobra-focus, combobox.kobra-focus button { box-shadow: inset 0 0 0 4px #55ebca; background-image: none;
                       background-color: #10485a; color: white; transition: none; }
        window.kobra-picker { background: #101d2b; border: 2px solid #55ebca; padding: 6px; }
        window.kobra-picker label { color: white; font: 16px Sans; padding: 0; margin: 0; }
        window.kobra-picker label.kobra-current { background: #55ebca; color: #0b1a25; font-weight: bold; }
        .kobra-arm { box-shadow: inset 0 0 0 5px #ffb833; background-image: none;
                     background-color: #703600; color: white; transition: none; }
        """)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),self.css,1000)

    def highlight(self,widget,armed):
        highlight=(widget,armed) if widget is not None else None
        if self.paint==highlight:return
        if self.paint:
            old=self.paint[0].get_style_context()
            old.remove_class("kobra-focus")
            old.remove_class("kobra-arm")
        self.paint=highlight
        if highlight:
            reveal(widget)
            widget.get_style_context().add_class("kobra-arm" if armed else "kobra-focus")
            widget.queue_draw()

    def respond(self,answer):
        v=self.lista
        if self.fast and v:
            if v.page!='Connection' and v.sub.mode!='connection':v.display.leave()
            if v.surface and v.surface.get_mapped():
                v.surface.get_window().process_updates(True)
                Gdk.flush()
            data=v.source.read()
            job=data.get('print_stats',{}).get('state')
            printing=job in ('printing','paused')
            if self.has_light:
                # Wake once per transition, never on progress or temperature updates.
                wake=self.new_alert
                if data:
                    state=(job,bool(data.get('pause_resume',{}).get('is_paused')),
                           data.get('webhooks',{}).get('state'),bool(data.get('AFC',{}).get('error_state')))
                    wake|=self.last_job is not None and state!=self.last_job
                    self.last_job=state
                light=v.display.light_command or (64 if wake else 0)
                v.display.light_command=0
                prefix=bytes((254,v.display.command,int(printing),light))
            else:prefix=bytes((255,v.display.command,int(printing)))
            answer=answer[:1]+prefix+answer[1:]
            v.display.command=0
        self.pipe.send(answer)

    def keep_display_visible(self,win,packet):
        # Encoder events travel over the private socket, so GTK never sees
        # physical activity. Only the S2 should manage idle brightness.
        saver=win.screensaver
        if self.virtual_screen is not win or (saver.is_showing and not self.closing_saver):
            cfg=win._config
            cfg.set("main","screen_blanking","off")
            cfg.set("main","screen_blanking_printing","off")
            if win.use_dpms:win.set_dpms(False)
            win.set_screenblanking_timeout("off")
            # Hide the virtual monitor controls in this instance only. Leave
            # the settings metadata intact for KlipperScreen's config writer.
            for item in cfg.get_configurable_options():
                for key in ("screen_blanking","screen_blanking_printing","use_dpms","screensaver_wake_delay"):
                    if key in item:item[key]["type"]=None
            self.virtual_screen=win
        if not saver.is_showing and not self.closing_saver:return False
        if saver.is_showing and not self.closing_saver:
            saver.close()
        self.closing_saver=saver.is_showing
        # Discard any presses received behind the overlay, including during
        # the delayed wake. Never replay them on the newly visible panel.
        c=self.ctrl
        c.pos,c.short,c.long,_,c.errors=struct.unpack(">iBBBB",packet)
        c.reset()
        self.respond(b"\0idle waking")
        return True

    def home_gesture(self,win,packet):
        # The S2 sends cumulative counters. Consume a hold once, before any click handler.
        c=self.ctrl
        pos,short,long,token,errors=struct.unpack(">iBBBB",packet)
        holds=(long-c.long)%256
        if not holds:return False
        valid=(holds==1 and short==c.short and errors==c.errors and
               pos==c.pos and token==c.token and token!=0)
        c.pos,c.short,c.long,c.errors=pos,short,long,errors
        c.context=c.selected=c.resume=None
        c.reset()
        if valid and win and not win.screensaver.is_showing:
            if self.picker:
                self.picker.window.destroy()
                self.picker=None
            self.highlight(None,False)
            if self.lista.return_home(win):
                # Counters were consumed above. Render now, before the next Wi-Fi capture.
                answer=(self.themed_frame(win,packet) if win._cur_panels==['splash_screen']
                        else self.lista.process(win,c,packet))
                if answer is not None:
                    self.respond(answer)
                    return True
        self.respond(b"\0home" if valid else b"\0idle stale hold")
        return True

    def themed_frame(self,win,packet):
        view=self.lista
        sub=view.sub
        stack=tuple(win._cur_panels)
        if stack and stack[0]=='splash_screen' and view.root!='splash_screen':
            # Drop any pending print action before displaying recovery controls.
            sub.leave()
            sub.saved.clear()
            view.classic=view.context=view.identity=None
            view.home('Home')
            view.root='splash_screen'
        if not view.classic and (len(win._cur_panels)>1 or win.dialogs or win.popup_message or sub.zjob
                or stack in (('job_status',),('splash_screen',))):
            answer=sub.process(win,self.ctrl,packet)
            if answer is not None:
                view.identity=None
                return answer
        elif not view.classic and sub.context:sub.leave()
        if (self.picker or win.dialogs or win.keyboard or win.popup_message or
                any(w!=win and w.get_visible() and w.get_modal() for w in Gtk.Window.list_toplevels())):
            return None
        return view.process(win,self.ctrl,packet)

    def tick(self):
        try:packet=self.pipe.recv(32)
        except BlockingIOError:return True
        except OSError:return False
        self.has_light=len(packet) in (27,28)
        self.fast=len(packet) in (26,27,28)
        if len(packet) in (20,21,26,27,28):
            if self.lista:
                ip,uptime,fps10,ack=struct.unpack(">4sIHH",packet[8:20])
                self.lista.link=(socket.inet_ntoa(ip),uptime,fps10/10,ack)
                if len(packet)>=21:self.lista.link+=struct.unpack("b",packet[20:21])
                if self.fast:
                    self.lista.link+=struct.unpack(">BHH",packet[21:26])
                    if self.has_light:self.lista.link+=(packet[26]&127,)
                    if len(packet)==28 and packet[27]!=255:self.lista.link+=(packet[27],)
                    if self.lista.display.expire():self.ctrl.reset()
            packet=packet[:8]
        if len(packet)!=8:return False
        win=next((w for w in Gtk.Window.list_toplevels() if isinstance(w,screen.KlipperScreen)),None)
        alert=bool(win and (win.dialogs or win.popup_message))
        self.new_alert=alert and not self.alert
        self.alert=alert
        if self.lista:
            try:
                if win and self.keep_display_visible(win,packet):return True
                if self.home_gesture(win,packet):return True
                if win and not win.screensaver.is_showing:
                    answer=self.themed_frame(win,packet)
                    if answer is not None:
                        if answer in (b"\0native",b"\0refresh list",b"\0back list",b"\0dismiss") and not self.lista.classic:
                            # GTK can put a dialog above the theme during clicked(). Draw
                            # the destination before acknowledging, without replaying input.
                            c=self.ctrl
                            neutral=struct.pack(">iBBBB",c.pos,c.short,c.long,0,c.errors)
                            self.themed_frame(win,neutral)
                        self.highlight(None,False)
                        self.respond(answer)
                        return True
                if win and win.popup_message and not win.dialogs and not self.picker:
                    self.lista.hide()
                    new=self.notice!=win.popup_message
                    self.notice=win.popup_message
                    pos,short,long,token,errors=struct.unpack(">iBBBB",packet)
                    c=self.ctrl
                    close=(not new and token==c.token and c.pos==pos and c.errors==errors
                           and (short!=c.short or long!=c.long))
                    c.pos,c.short,c.long,c.errors=pos,short,long,errors
                    c.context=c.selected=None
                    if new or close:c.reset()
                    if close:win.close_popup_message()
                    self.respond(bytes([0 if close else c.token])+b"idle aviso")
                    return True
                self.notice=None
                self.lista.hide()
            except Exception:
                import logging
                logging.exception("Vista B suspendida")
                self.lista.hide()
                self.lista=None
                self.ctrl.context=None
                self.ctrl.reset()
        context,choices=controls(win) if win else (None,[])
        if self.picker:
            if self.picker.valid(context,choices):
                context,choices=self.picker.context,self.picker.options
            else:
                restore=self.picker.origin==context and self.picker.choice in choices
                self.ctrl.context=context if restore else None
                self.ctrl.selected=self.picker.choice if restore else None
                self.picker.window.destroy()
                self.picker=None
                self.ctrl.reset()
                # Discard the current detent or click when the model changes.
                self.ctrl.pos,self.ctrl.short,self.ctrl.long,_,self.ctrl.errors=struct.unpack(">iBBBB",packet)
        action=self.ctrl.feed(packet,context,choices,time.monotonic())
        target=self.ctrl.selected[0] if self.ctrl.selected else None
        kind=role(self.ctrl.selected)
        if action=="pick":
            self.picker=Picker(context,self.ctrl.selected)
            self.picker.show(max(0,self.picker.active))
            token=0
        elif self.picker:
            picker=self.picker
            if action in ("commit","discard"):
                picker.window.destroy()
                self.picker=None
                self.ctrl.context=picker.origin
                self.ctrl.selected=picker.choice
                if action=="commit" and self.ctrl.slot!=picker.active:
                    target.set_active(self.ctrl.slot)
                token=0
            else:
                picker.show(self.ctrl.slot)
                token=self.ctrl.token
        elif action in ("open","activate","back","dismiss"):
            self.highlight(None,False)
            if action=="dismiss":
                kind="dismiss"
                next(c[0] for c in choices if role(c)=="dismiss").clicked()
            elif action=="back": win.base_panel.back()
            elif isinstance(target,Gtk.Switch): target.set_active(not target.get_active())
            else: target.clicked()
            # Rebuild on the next tick. Keep the selected distance while
            # the same panel remains visible.
            if action!="activate":
                self.ctrl.context=None
                self.ctrl.selected=None
            token=0
        else:
            self.highlight(target,bool(self.ctrl.arm))
            token=self.ctrl.token if context else 0
        zone="panel"
        if context is None:
            zone="keyboard" if win and win.keyboard else "blocked"
        elif context[0]=="dialog":zone="dialog"
        elif context[0]=="dropdown":zone="dropdown"
        elif kind in SIDE_KEYS:zone="sidebar"
        elif context[0]=="main_menu":zone="main"
        reason=self.ctrl.reason or "ok"
        self.respond(bytes([token])+f"{action} {len(choices)} {self.ctrl.slot} {zone} {kind} {reason}".encode())
        return True

if __name__=="__main__":
    import gi
    gi.require_version("Gtk","3.0")
    gi.require_version("Gdk","3.0")
    from gi.repository import GLib,Gtk,Gdk,Pango
    sys.path.insert(0,os.getcwd())
    import screen
    pipe=socket.socket(fileno=int(sys.argv.pop(1)))
    pipe.setblocking(False)
    bridge=Bridge(pipe)
    GLib.io_add_watch(pipe.fileno(),GLib.IO_IN|GLib.IO_HUP,lambda *_:bridge.tick())
    screen.main()
