#client.py
# -*- coding: utf-8 -*-
import wx
import socket
import json
import threading
import time
from datetime import datetime

SERVER_HOST, SERVER_PORT = "127.0.0.1", 5000

def send_request(data: dict) -> dict:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.connect((SERVER_HOST, SERVER_PORT))
    s.send(json.dumps(data).encode())
    raw = s.recv(4096)
    s.close()
    if not raw:
        return {"status": "fail", "msg": "无数据"}
    try:
        return json.loads(raw.decode())
    except json.JSONDecodeError:
        return {"status": "fail", "msg": "JSON 错误"}

# -------------------------------- 登录 --------------------------------
"""
实现登录界面构建与登录逻辑的实现
"""
#登录界面构建
class LoginFrame(wx.Frame):
    def __init__(self):
        super().__init__(None, title="登录", size=(300, 250))
        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.username = wx.TextCtrl(panel); self.username.SetHint("用户名")
        self.password = wx.TextCtrl(panel, style=wx.TE_PASSWORD); self.password.SetHint("密码")
        login_btn = wx.Button(panel, label="登录"); register_btn = wx.Button(panel, label="注册")
        for w in (self.username, self.password, login_btn, register_btn):
            vbox.Add(w, 0, wx.EXPAND | wx.ALL, 10)
        panel.SetSizer(vbox)
        login_btn.Bind(wx.EVT_BUTTON, self.on_login)
        register_btn.Bind(wx.EVT_BUTTON, lambda e: RegisterFrame().Show())
        self.Centre(); self.Show()

    #注册逻辑函数
    def on_login(self, _):
        username, password = self.username.GetValue().strip(), self.password.GetValue().strip()
        if not username or not password:
            wx.MessageBox("请输入用户名和密码"); return
        resp = send_request({"action": "login", "username": username, "password": password})
        if resp.get("status") == "success":
            MainFrame(resp["user"], resp.get("friends", []), resp.get("requests", []),
                      resp.get("grouped", {}), resp.get("no_group", [])).Show()
            self.Close()
        else:
            wx.MessageBox(resp.get("msg", "登录失败"))

# -------------------------------- 注册 --------------------------------
"""
实现注册界面构建与登录逻辑的实现
"""
#注册界面构建
class RegisterFrame(wx.Frame):
    def __init__(self):
        super().__init__(None, title="注册", size=(300, 400))
        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.username = wx.TextCtrl(panel); self.username.SetHint("用户名")
        self.nickname = wx.TextCtrl(panel); self.nickname.SetHint("昵称")
        self.age = wx.TextCtrl(panel); self.age.SetHint("年龄")
        self.sex = wx.TextCtrl(panel); self.sex.SetHint("性别(M/F)")
        self.tel = wx.TextCtrl(panel); self.tel.SetHint("电话")
        self.password = wx.TextCtrl(panel, style=wx.TE_PASSWORD); self.password.SetHint("密码")
        for w in (self.username, self.nickname, self.age, self.sex, self.tel, self.password):
            vbox.Add(w, 0, wx.EXPAND | wx.ALL, 5)
        btn = wx.Button(panel, label="注册")
        btn.Bind(wx.EVT_BUTTON, self.on_reg)
        vbox.Add(btn, 0, wx.EXPAND | wx.ALL, 5)
        panel.SetSizer(vbox); self.Centre()

    #注册逻辑函数
    def on_reg(self, _):
        data = {k: getattr(self, k).GetValue().strip() for k in
                ("username", "nickname", "age", "sex", "tel", "password")}
        data["action"] = "register"
        if any(not v for k, v in data.items() if k != "action"):
            wx.MessageBox("请填写所有字段"); return
        resp = send_request(data)
        wx.MessageBox(resp.get("msg", "注册失败"))
        if resp.get("status") == "success":
            self.Close()

# -------------------------------- 聊天窗口 --------------------------------
"""实现两个用户之间的实时文字聊天，可以发送和接收消息，每两秒更新一次，以获取新消息"""
class ChatFrame(wx.Frame):
    def __init__(self, parent, user, friend):
        super().__init__(parent, title=f"与 {friend['nickname']} 聊天", size=(500, 600))
        self.user, self.friend, self.parent = user, friend, parent
        self.message_ids = {}   #记录已显示消息，防止重复显示
        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        #聊天记录显示
        self.chat_text = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        vbox.Add(self.chat_text, 1, wx.EXPAND | wx.ALL, 5)
        #底部输入
        hbox = wx.BoxSizer(wx.HORIZONTAL)
        self.input_text = wx.TextCtrl(panel, style=wx.TE_PROCESS_ENTER)
        #绑定事件
        send_btn = wx.Button(panel, label="发送")
        hbox.Add(self.input_text, 1, wx.ALL, 5); hbox.Add(send_btn, 0, wx.ALL, 5)
        vbox.Add(hbox, 0, wx.EXPAND)
        panel.SetSizer(vbox)
        send_btn.Bind(wx.EVT_BUTTON, self.on_send)
        self.input_text.Bind(wx.EVT_TEXT_ENTER, self.on_send)
        self.Bind(wx.EVT_CLOSE, self.OnClose)
        self.running, self.last_msg_id, self.pending_id = True, 0, None
        self.load_messages()
        threading.Thread(target=self.poll_new, daemon=True).start()
        self.Show()

    #加载历史聊天记录的函数
    def load_messages(self):
        resp = send_request({"action": "get_messages", "user_id": self.user["id"], "friend_id": self.friend["id"]})
        if resp.get("status") == "success":
            for m in resp["messages"]:
                self.display(m)
                self.last_msg_id = max(self.last_msg_id, m["id"])

    #轮询更新函数（2秒/轮）
    def poll_new(self):
        while self.running:
            time.sleep(2)
            try:
                res = send_request({"action": "get_new_messages", "user_id": self.user["id"],
                                    "friend_id": self.friend["id"], "last_msg_id": self.last_msg_id})
                if res.get("status") == "success":
                    for m in res["messages"]:
                        wx.CallAfter(self.display, m)
                        self.last_msg_id = max(self.last_msg_id, m["id"])
            except Exception as e:
                print("poll error:", e)

    def display(self, m):
        if m["id"] in self.message_ids:
            return
        sender = "我" if m["sender_id"] == self.user["id"] else self.friend["nickname"]
        ts = datetime.fromtimestamp(m["timestamp"]).strftime("%Y-%m-%d %H:%M:%S")
        mark = "✓✓" if m["sender_id"] == self.user["id"] and m["status"] == "delivered" else "✓"
        #实际使用时仅执行了else，但不影响运行，保留，作已发送标识
        self.chat_text.AppendText(f"[{ts}] {sender}: {m['message']} {mark}\n")
        self.message_ids[m["id"]] = m["status"]

    #发送消息逻辑函数
    def on_send(self, _):
        txt = self.input_text.GetValue().strip()
        if not txt:
            return
        resp = send_request({"action": "send_message", "sender_id": self.user["id"],
                             "receiver_id": self.friend["id"], "content": txt})
        if resp.get("status") == "success":
            self.pending_id = resp["message_id"]
            self.input_text.Clear()
            self.last_msg_id = max(self.last_msg_id, resp["message_id"])
        else:
            wx.MessageBox(resp.get("msg", "发送失败"))

    #窗口关闭
    def OnClose(self, e):
        self.running = False; e.Skip()

# -------------------------------- 好友请求 --------------------------------
"""
实现好友请求管理，用于查看和处理收到的好友请求
"""
class FriendRequestsFrame(wx.Frame):
    def __init__(self, parent, user):
        super().__init__(parent, title="好友请求", size=(400, 300))
        self.user, self.parent = user, parent
        #创建页面
        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        #好友请求列表（表格形式）
        self.list = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.BORDER_SUNKEN)
        for i, w in enumerate(("用户名", "昵称", "操作")):
            self.list.InsertColumn(i, w, width=120)
        vbox.Add(self.list, 1, wx.EXPAND | wx.ALL, 5)
        #按钮
        hbox = wx.BoxSizer(wx.HORIZONTAL)
        for lbl in ("同意", "拒绝", "关闭"):
            btn = wx.Button(panel, label=lbl)
            hbox.Add(btn, 0, wx.ALL, 5)
            if lbl == "同意":
                btn.Bind(wx.EVT_BUTTON, self.on_accept)
            elif lbl == "拒绝":
                btn.Bind(wx.EVT_BUTTON, self.on_reject)
            else:
                btn.Bind(wx.EVT_BUTTON, lambda e: self.Close())
        vbox.Add(hbox, 0, wx.ALIGN_CENTER)
        panel.SetSizer(vbox); self.Centre(); self.load(); self.Show()

    #加载好友请求列表
    def load(self):
        self.list.DeleteAllItems()
        resp = send_request({"action": "get_requests", "user_id": self.user["id"]})
        if resp.get("status") == "success":
            self.requests = resp.get("requests", [])
            for i, r in enumerate(self.requests):
                index = self.list.InsertItem(i, r["username"])
                self.list.SetItem(index, 1, r["nickname"])
                self.list.SetItem(index, 2, "待处理")
                self.list.SetItemData(index, i)

    #同意好友请求
    def on_accept(self, _):
        idx = self.list.GetFirstSelected()
        if idx == -1: wx.MessageBox("请选择"); return
        req = self.requests[self.list.GetItemData(idx)]
        resp = send_request({"action": "respond_request", "request_id": req["id"], "response": "accept"})
        if resp.get("status") == "success":
            wx.MessageBox("已添加"); self.load(); self.parent.reload_friends()
        else:
            wx.MessageBox(resp.get("msg", "失败"))

    # 拒绝好友请求
    def on_reject(self, _):
        idx = self.list.GetFirstSelected()
        if idx == -1: wx.MessageBox("请选择"); return
        req = self.requests[self.list.GetItemData(idx)]
        resp = send_request({"action": "respond_request", "request_id": req["id"], "response": "reject"})
        if resp.get("status") == "success":
            wx.MessageBox("已拒绝"); self.load()
        else:
            wx.MessageBox(resp.get("msg", "失败"))

# -------------------------------- 主界面（含分组树） --------------------------------
class MainFrame(wx.Frame):
    def __init__(self, user, friends, requests, grouped: dict, no_group: list):
        super().__init__(None, title=f"主界面 - {user['nickname']}", size=(700, 600))
        self.user, self.friends, self.requests = user, friends, requests
        self.grouped, self.no_group = grouped, no_group  # 分组数据
        self.group_id_map = {}  # group_name -> group_id（本地缓存）
        panel = wx.Panel(self)
        splitter = wx.SplitterWindow(panel)
        left_panel = wx.Panel(splitter)
        right_panel = wx.Panel(splitter)
        splitter.SplitVertically(left_panel, right_panel, 250)

        # ---- 左侧：分组树 ----
        vbox_left = wx.BoxSizer(wx.VERTICAL)
        self.tree = wx.TreeCtrl(left_panel, style=wx.TR_DEFAULT_STYLE | wx.TR_HAS_BUTTONS)
        self.root = self.tree.AddRoot("好友分组")
        self.rebuild_tree()
        vbox_left.Add(self.tree, 1, wx.EXPAND | wx.ALL, 5)

        # 工具栏：新建分组
        toolbar = wx.ToolBar(left_panel)
        toolbar.AddTool(1, "新建分组", wx.ArtProvider.GetBitmap(wx.ART_NEW))
        toolbar.Realize()
        vbox_left.Add(toolbar, 0, wx.EXPAND)
        left_panel.SetSizer(vbox_left)

        # ---- 右侧：搜索 + 结果 + 按钮 ----
        vbox_right = wx.BoxSizer(wx.VERTICAL)
        search_box = wx.BoxSizer(wx.HORIZONTAL)
        self.search_text = wx.TextCtrl(right_panel)
        search_btn = wx.Button(right_panel, label="搜索")
        search_box.Add(self.search_text, 1, wx.ALL, 5); search_box.Add(search_btn, 0, wx.ALL, 5)
        vbox_right.Add(search_box, 0, wx.EXPAND)

        #搜索结果列表
        self.search_results = wx.ListCtrl(right_panel, style=wx.LC_REPORT | wx.BORDER_SUNKEN)
        for i, w in enumerate(("用户名", "昵称", "状态")):
            self.search_results.InsertColumn(i, w, width=100)
        vbox_right.Add(self.search_results, 1, wx.EXPAND | wx.ALL, 5)

        #功能按钮区
        btn_box = wx.BoxSizer(wx.HORIZONTAL)
        for lbl in ("添加好友", "删除好友", "好友请求", "退出"):
            btn = wx.Button(right_panel, label=lbl)
            btn_box.Add(btn, 0, wx.ALL, 5)
            if lbl == "添加好友":
                btn.Bind(wx.EVT_BUTTON, self.on_add)
            elif lbl == "删除好友":
                # 就改这里：直接弹出好友选择列表，然后发送删除请求
                btn.Bind(wx.EVT_BUTTON, self.on_delete_friend)
            elif lbl == "好友请求":
                btn.Bind(wx.EVT_BUTTON, lambda e: FriendRequestsFrame(self, self.user).Show())
            else:
                btn.Bind(wx.EVT_BUTTON, self.on_logout)
        vbox_right.Add(btn_box, 0, wx.ALIGN_CENTER)
        right_panel.SetSizer(vbox_right)

        main_box = wx.BoxSizer(wx.VERTICAL); main_box.Add(splitter, 1, wx.EXPAND)
        panel.SetSizer(main_box)

        # ---- 事件 ----
        search_btn.Bind(wx.EVT_BUTTON, self.on_search)
        self.tree.Bind(wx.EVT_TREE_ITEM_RIGHT_CLICK, self.on_tree_right_click)
        self.tree.Bind(wx.EVT_TREE_ITEM_ACTIVATED, self.on_tree_double_click)
        toolbar.Bind(wx.EVT_TOOL, lambda e: self.create_group())

        if self.requests:
            wx.MessageBox(f"您有 {len(self.requests)} 个好友请求", "提示")
        self.Centre(); self.Show()

    # ---------- 树形操作 ----------
    def rebuild_tree(self):
        self.tree.DeleteChildren(self.root)
        # 已分组节点
        for gname, friends in self.grouped.items():
            gitem = self.tree.AppendItem(self.root, f"{gname} ({len(friends)})")
            self.tree.SetItemData(gitem, ("group", gname))
            for f in friends:
                item = self.tree.AppendItem(gitem, f"{f['nickname']} ({'在线' if f['online'] else '离线'})")
                self.tree.SetItemData(item, ("friend", f, gname))
        # 未分组
        if self.no_group:
            ngitem = self.tree.AppendItem(self.root, f"未分组 ({len(self.no_group)})")
            self.tree.SetItemData(ngitem, ("no_group", None))
            for f in self.no_group:
                item = self.tree.AppendItem(ngitem, f"{f['nickname']} ({'在线' if f['online'] else '离线'})")
                self.tree.SetItemData(item, ("friend", f, None))
        self.tree.Expand(self.root)

    #右键点击树节点的菜单处理
    def on_tree_right_click(self, e):
        item = e.GetItem()
        if not item.IsOk(): return
        typ, *data = self.tree.GetItemData(item)
        menu = wx.Menu()
        if typ == "group":
            gname = data[0]
            menu.Append(1, "重命名"); menu.Append(2, "删除分组")
            menu.Bind(wx.EVT_MENU, lambda e: self.rename_group(gname), id=1)
            menu.Bind(wx.EVT_MENU, lambda e: self.delete_group(gname), id=2)
        elif typ == "friend":
            friend, gname = data
            if gname:  # 已在分组
                menu.Append(3, "移出分组")
                menu.Bind(wx.EVT_MENU, lambda e: self.move_friend(friend, None), id=3)
            # 可以移到其它组
            move_menu = wx.Menu()
            for gn in self.grouped.keys():
                if gn == gname: continue
                move_menu.Append(wx.ID_ANY, gn)
                move_menu.Bind(wx.EVT_MENU, lambda e, g=gn: self.move_friend(friend, g))
            menu.AppendSubMenu(move_menu, "移动到分组")
        self.PopupMenu(menu)

    #双击树节点，打开聊天窗口
    def on_tree_double_click(self, e):
        item = e.GetItem()
        typ, *data = self.tree.GetItemData(item)
        if typ == "friend":
            friend = data[0]
            ChatFrame(self, self.user, friend)

    # ---------- 分组管理 ----------
    #创建分组
    def create_group(self):
        dlg = wx.TextEntryDialog(self, "请输入新分组名称：")
        if dlg.ShowModal() == wx.ID_OK:
            name = dlg.GetValue().strip()
            if not name: return
            resp = send_request({"action": "create_group", "user_id": self.user["id"], "group_name": name})
            if resp.get("status") == "success":
                self.grouped[name] = []
                self.rebuild_tree()
            else:
                wx.MessageBox(resp.get("msg", "失败"))

    #重命名分组
    def rename_group(self, old_name):
        dlg = wx.TextEntryDialog(self, "新分组名称：", value=old_name)
        if dlg.ShowModal() == wx.ID_OK:
            new = dlg.GetValue().strip()
            if not new or new == old_name: return
            # 这里简化：用 group_name 定位，实际可传 group_id
            resp = send_request({"action": "rename_group", "user_id": self.user["id"],
                                 "group_id": 0, "new_name": new})
            if resp.get("status") == "success":
                self.grouped[new] = self.grouped.pop(old_name)
                self.rebuild_tree()
            else:
                wx.MessageBox(resp.get("msg", "失败"))

    #删除分组
    def delete_group(self, gname):
        if wx.MessageBox(f"确认删除分组 '{gname}' ？\n（好友不会被删除）", "确认",
                         wx.OK | wx.CANCEL) != wx.OK: return
        resp = send_request({"action": "delete_group", "user_id": self.user["id"], "group_id": 0})
        if resp.get("status") == "success":
            self.grouped.pop(gname, None)
            self.rebuild_tree()
        else:
            wx.MessageBox(resp.get("msg", "失败"))

    #移动好友到指定分组
    def move_friend(self, friend, to_group_name):
        # to_group_name=None 表示移出
        resp = send_request({"action": "move_friend_to_group", "user_id": self.user["id"],
                             "friend_id": friend["id"], "group_id": 0 if to_group_name else None})
        if resp.get("status") == "success":
            # 本地刷新：从所有分组移除
            for gname, flist in self.grouped.items():
                self.grouped[gname] = [f for f in flist if f["id"] != friend["id"]]
            self.no_group = [f for f in self.no_group if f["id"] != friend["id"]]
            if to_group_name:
                self.grouped.setdefault(to_group_name, []).append(friend)
            else:
                self.no_group.append(friend)
            self.rebuild_tree()
        else:
            wx.MessageBox(resp.get("msg", "失败"))

    # ---------- 搜索 / 添加 / 删除 ----------
    def on_search(self, _):
        kw = self.search_text.GetValue().strip()
        if not kw: wx.MessageBox("请输入关键词"); return
        self.search_results.DeleteAllItems()
        resp = send_request({"action": "search_user", "keyword": kw, "user_id": self.user["id"]})
        if resp.get("status") == "success":
            for i, u in enumerate(resp["results"]):
                idx = self.search_results.InsertItem(i, u["username"])
                self.search_results.SetItem(idx, 1, u["nickname"])
                self.search_results.SetItem(idx, 2, u["status"])
                self.search_results.SetItemData(idx, u["id"])

    def on_add(self, _):
        idx = self.search_results.GetFirstSelected()
        if idx == -1: wx.MessageBox("请选择用户"); return
        fid = self.search_results.GetItemData(idx)
        resp = send_request({"action": "add_friend", "user_id": self.user["id"], "friend_id": fid})
        wx.MessageBox(resp.get("msg", "失败"))

    def on_delete_friend(self, _):
        # 把所有好友拼成一个可选列表
        all_friends = []
        for gname, friends in self.grouped.items():
            all_friends.extend(friends)
        all_friends.extend(self.no_group)

        if not all_friends:
            wx.MessageBox("暂无好友可删");
            return

        # 用 SingleChoiceDialog 让用户选
        choices = [f"{f['nickname']}({f['username']})" for f in all_friends]
        dlg = wx.SingleChoiceDialog(self, "请选择要删除的好友：", "删除好友", choices)
        if dlg.ShowModal() != wx.ID_OK:
            return
        idx = dlg.GetSelection()
        dlg.Destroy()
        to_del = all_friends[idx]

        if wx.MessageBox(f"确认删除好友 {to_del['nickname']} ？", "确认",
                         wx.OK | wx.CANCEL) != wx.OK:
            return

        resp = send_request({"action": "delete_friend",
                             "user_id": self.user["id"],
                             "friend_id": to_del["id"]})
        if resp.get("status") == "success":
            wx.MessageBox("已删除")
            # 本地立即去掉
            for gname, flist in self.grouped.items():
                self.grouped[gname] = [f for f in flist if f["id"] != to_del["id"]]
            self.no_group = [f for f in self.no_group if f["id"] != to_del["id"]]
            self.rebuild_tree()
        else:
            wx.MessageBox(resp.get("msg", "删除失败"))

    #退出登录
    def on_logout(self, _):
        resp = send_request({"action": "logout", "user_id": self.user["id"]})
        if resp.get("status") == "success":
            wx.MessageBox("已退出"); self.Close(); LoginFrame().Show()

    # ---------- 外部调用：刷新好友 ----------
    def reload_friends(self):
        resp = send_request({"action": "get_groups_with_friends", "user_id": self.user["id"]})
        if resp.get("status") == "success":
            self.grouped = resp.get("grouped", {})
            self.no_group = resp.get("no_group", [])
            self.rebuild_tree()

# -------------------------------- 入口 --------------------------------
if __name__ == "__main__":
    app = wx.App()
    LoginFrame()
    app.MainLoop()