#server.py
# -*- coding: utf-8 -*-
import socket
import threading
import json
import pymysql
import hashlib
from datetime import datetime

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": " ",    #空
    "database": "chatdb2",
    "charset": "utf8mb4"
}

# ---------- 工具 ----------
def db_connection():
    return pymysql.connect(**DB_CONFIG)

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def verify_password(stored: str, raw: str) -> bool:
    return stored == hash_password(raw)

def get_user_id(username: str) -> int | None:
    with db_connection() as db:
        cursor = db.cursor()
        cursor.execute("SELECT id FROM chat_users WHERE username=%s", (username,))
        row = cursor.fetchone()
        return row[0] if row else None

def check_friendship(uid: int, fid: int):
    with db_connection() as db:
        cursor = db.cursor()
        cursor.execute(
            "SELECT id,status FROM friendships "
            "WHERE (user_id=%s AND friend_id=%s) OR (user_id=%s AND friend_id=%s)",
            (uid, fid, fid, uid))
        return cursor.fetchone()

# ---------- 分组：查 / 增 / 改 / 删 / 移动 ----------
def get_groups_with_friends(uid: int):
    """
    返回：
        grouped  = {group_name: [friend_dict, ...]}
        no_group = [friend_dict, ...]
    去重、兼容 ONLY_FULL_GROUP_BY
    """
    with db_connection() as db:
        cursor = db.cursor(pymysql.cursors.DictCursor)
        # 1. 已分组好友
        cursor.execute("""
            SELECT MAX(g.id)          AS group_id,
                   MAX(g.group_name)  AS group_name,
                   u.id, u.username, u.nickname, u.online
            FROM friend_groups g
            JOIN friend_group_members m ON m.group_id = g.id
            JOIN friendships fs ON fs.id = m.friendship_id
            JOIN chat_users u ON u.id = IF(fs.user_id=%s, fs.friend_id, fs.user_id)
            WHERE g.user_id = %s AND fs.status = 'accepted'
            GROUP BY u.id, u.username, u.nickname, u.online
        """, (uid, uid))
        grouped = {}
        for row in cursor.fetchall():
            gn = row['group_name']
            grouped.setdefault(gn, []).append({
                "id": row["id"], "username": row["username"],
                "nickname": row["nickname"], "online": row["online"],
                "group_id": row["group_id"]
            })

        # 2. 未分组好友（只取“我发起”的一半，避免双向重复）
        cursor.execute("""
            SELECT u.id, u.username, u.nickname, u.online
            FROM friendships fs
            JOIN chat_users u ON u.id = fs.friend_id
            LEFT JOIN friend_group_members m ON m.friendship_id = fs.id
            WHERE fs.user_id = %s
              AND fs.status = 'accepted'
              AND m.id IS NULL
            GROUP BY u.id, u.username, u.nickname, u.online
        """, (uid,))
        no_group = cursor.fetchall()
        return grouped, no_group


# ---------- 客户端处理 ----------
def handle_client(conn: socket.socket, addr):
    print(f"Connected by {addr}")
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                break
            try:
                msg = json.loads(data.decode())
            except json.JSONDecodeError:
                continue
            action = msg.get("action")
            resp = {}

            # --------------- 登录（返回分组） ---------------
            if action == "login":
                username = msg.get("username")
                password = msg.get("password")
                if not username or not password:
                    resp = {"status": "fail", "msg": "请输入用户名和密码"}
                    conn.send(json.dumps(resp).encode()); continue
                with db_connection() as db:
                    cursor = db.cursor(pymysql.cursors.DictCursor)
                    cursor.execute("SELECT * FROM chat_users WHERE username=%s", (username,))
                    user = cursor.fetchone()
                    if not user or not verify_password(user["password_hash"], password):
                        resp = {"status": "fail", "msg": "用户名或密码错误"}
                        conn.send(json.dumps(resp).encode()); continue
                    cursor.execute("UPDATE chat_users SET online=1 WHERE id=%s", (user["id"],))
                    db.commit()
                    # 好友 & 请求 & 分组
                    cursor.execute(
                        "SELECT u.id,u.username,u.nickname,u.online "
                        "FROM friendships f JOIN chat_users u ON u.id=f.friend_id "
                        "WHERE f.user_id=%s AND f.status='accepted'", (user["id"],))
                    friends = cursor.fetchall()
                    cursor.execute(
                        "SELECT f.id,u.username,u.nickname "
                        "FROM friendships f JOIN chat_users u ON u.id=f.user_id "
                        "WHERE f.friend_id=%s AND f.status='pending'", (user["id"],))
                    requests = cursor.fetchall()
                    grouped, no_group = get_groups_with_friends(user["id"])
                    resp = {
                        "status": "success",
                        "user": {"id": user["id"], "username": user["username"], "nickname": user["nickname"]},
                        "friends": friends,
                        "requests": requests,
                        "grouped": grouped,
                        "no_group": no_group
                    }
                conn.send(json.dumps(resp).encode())

            # --------------- 注册 ---------------
            elif action == "register":
                u = {k: msg.get(k) for k in ("username", "nickname", "age", "sex", "tel", "password")}
                if any(not v for v in u.values()):
                    resp = {"status": "fail", "msg": "所有字段必填"}
                    conn.send(json.dumps(resp).encode()); continue
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute("SELECT id FROM chat_users WHERE username=%s", (u["username"],))
                    if cursor.fetchone():
                        resp = {"status": "fail", "msg": "用户名已存在"}
                        conn.send(json.dumps(resp).encode()); continue
                    cursor.execute(
                        "INSERT INTO chat_users (username,nickname,age,sex,tel,password_hash) "
                        "VALUES (%s,%s,%s,%s,%s,%s)",
                        (u["username"], u["nickname"], u["age"], u["sex"], u["tel"], hash_password(u["password"])))
                    db.commit()
                    resp = {"status": "success", "msg": "注册成功", "user_id": cursor.lastrowid}
                conn.send(json.dumps(resp).encode())

            # --------------- 搜索用户 ---------------
            elif action == "search_user":
                keyword = msg.get("keyword")
                user_id = msg.get("user_id")
                if not keyword:
                    resp = {"status": "fail", "msg": "请输入关键词"}
                    conn.send(json.dumps(resp).encode()); continue
                with db_connection() as db:
                    cursor = db.cursor(pymysql.cursors.DictCursor)
                    cursor.execute(
                        "SELECT id,username,nickname,online FROM chat_users "
                        "WHERE username LIKE %s OR nickname LIKE %s", (f"%{keyword}%", f"%{keyword}%"))
                    users = cursor.fetchall()
                    results = []
                    for u in users:
                        if u["id"] == user_id: continue
                        fs = check_friendship(user_id, u["id"])
                        status = "not_friend"
                        if fs:
                            status = "already_friends" if fs[1] == "accepted" else "request_sent"
                        results.append({
                            "id": u["id"], "username": u["username"], "nickname": u["nickname"],
                            "online": u["online"], "status": status
                        })
                    resp = {"status": "success", "results": results}
                conn.send(json.dumps(resp).encode())

            # --------------- 添加好友 ---------------
            elif action == "add_friend":
                uid, fid = msg.get("user_id"), msg.get("friend_id")
                with db_connection() as db:
                    cursor = db.cursor()
                    fs = check_friendship(uid, fid)
                    if fs:
                        resp = {"status": "fail", "msg": "已是好友" if fs[1] == "accepted" else "请求已发送"}
                    else:
                        cursor.execute(
                            "INSERT INTO friendships (user_id,friend_id,status) VALUES (%s,%s,'pending')",
                            (uid, fid))
                        db.commit()
                        resp = {"status": "success", "msg": "好友请求已发送"}
                conn.send(json.dumps(resp).encode())

                # --------------- 拉取“发给我的好友请求” ---------------
            elif action == "get_requests":
                uid = msg.get("user_id")
                with db_connection() as db:
                    cursor = db.cursor(pymysql.cursors.DictCursor)
                    # 只要别人发给我、且仍是 pending 的
                    cursor.execute(
                        "SELECT f.id, u.username, u.nickname "
                        "FROM friendships f "
                        "JOIN chat_users u ON u.id = f.user_id "
                        "WHERE f.friend_id = %s AND f.status = 'pending'",
                        (uid,)
                    )
                    rows = cursor.fetchall()
                    resp = {"status": "success", "requests": rows}
                conn.send(json.dumps(resp).encode())

                # --------------- 主界面刷新好友+分组 ---------------
            elif action == "get_groups_with_friends":
                uid = msg.get("user_id")
                grouped, no_group = get_groups_with_friends(uid)
                resp = {"status": "success", "grouped": grouped, "no_group": no_group}
                conn.send(json.dumps(resp).encode())

            # --------------- 响应好友请求 ---------------
            elif action == "respond_request":
                req_id = msg.get("request_id")
                response = msg.get("response")
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute(
                        "SELECT user_id, friend_id FROM friendships WHERE id=%s",
                        (req_id,)
                    )
                    row = cursor.fetchone()
                    if not row:
                        resp = {"status": "fail", "msg": "请求不存在"}
                        conn.send(json.dumps(resp).encode())
                        continue
                    sender, receiver = row
                    ...

                    if response == "accept":
                        # 1. 把原请求改成 accepted
                        cursor.execute(
                            "UPDATE friendships SET status='accepted' WHERE id=%s", (req_id,)
                        )
                        # 2. 补反向记录
                        cursor.execute(
                            "INSERT INTO friendships (user_id, friend_id, status) VALUES (%s, %s, 'accepted')",
                            (receiver, sender)
                        )
                        resp = {"status": "success", "msg": "已接受"}
                    else:
                        cursor.execute("DELETE FROM friendships WHERE id=%s", (req_id,))
                        resp = {"status": "success", "msg": "已拒绝"}
                    db.commit()
                conn.send(json.dumps(resp).encode())

            # --------------- 删除好友 ---------------
            elif action == "delete_friend":
                uid, fid = msg.get("user_id"), msg.get("friend_id")
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute(
                        "DELETE FROM friendships "
                        "WHERE (user_id=%s AND friend_id=%s) OR (user_id=%s AND friend_id=%s)",
                        (uid, fid, fid, uid))
                    db.commit()
                    resp = {"status": "success", "msg": "删除成功"}
                conn.send(json.dumps(resp).encode())

            # --------------- 消息相关 ---------------
            elif action == "send_message":
                sid = msg.get("sender_id")
                rid = msg.get("receiver_id")
                content = msg.get("content")
                if not content:
                    resp = {"status": "fail", "msg": "内容不能为空"}
                    conn.send(json.dumps(resp).encode()); continue
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute(
                        "INSERT INTO chat_records (sender_id, receiver_id, message, status) VALUES (%s,%s,%s,'sent')",
                        (sid, rid, content))
                    db.commit()
                    resp = {"status": "success", "msg": "发送成功", "message_id": cursor.lastrowid}
                conn.send(json.dumps(resp).encode())

            elif action in ("get_messages", "get_new_messages"):
                uid, fid, last = msg.get("user_id"), msg.get("friend_id"), msg.get("last_msg_id", 0)
                sql = (
                    "SELECT id,sender_id,receiver_id,message,timestamp,status "
                    "FROM chat_records "
                    "WHERE (sender_id=%s AND receiver_id=%s) OR (sender_id=%s AND receiver_id=%s) "
                )
                params = [uid, fid, fid, uid]
                if action == "get_new_messages":
                    sql += " AND id>%s ORDER BY timestamp ASC"
                    params.append(last)
                else:
                    sql += " ORDER BY timestamp ASC"
                with db_connection() as db:
                    cursor = db.cursor(pymysql.cursors.DictCursor)
                    cursor.execute(sql, params)
                    rows = cursor.fetchall()
                    for r in rows:
                        if isinstance(r["timestamp"], datetime):
                            r["timestamp"] = int(r["timestamp"].timestamp())
                    resp = {"status": "success", "messages": rows}
                conn.send(json.dumps(resp).encode())


            elif action == "update_message_status":
                mid, st = msg.get("message_id"), msg.get("status")
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute("UPDATE chat_records SET status=%s WHERE id=%s", (st, mid))
                    db.commit()
                    resp = {"status": "success"}
                conn.send(json.dumps(resp).encode())

            # --------------- 分组管理 ---------------
            elif action == "create_group":
                uid, name = msg.get("user_id"), msg.get("group_name")
                if not name:
                    resp = {"status": "fail", "msg": "组名不能为空"}
                    conn.send(json.dumps(resp).encode()); continue
                with db_connection() as db:
                    cursor = db.cursor()
                    try:
                        cursor.execute("INSERT INTO friend_groups (user_id,group_name) VALUES (%s,%s)", (uid, name))
                        db.commit()
                        resp = {"status": "success", "group_id": cursor.lastrowid, "group_name": name}
                    except pymysql.IntegrityError:
                        resp = {"status": "fail", "msg": "组名已存在"}
                conn.send(json.dumps(resp).encode())

            elif action == "rename_group":
                uid, gid, new_name = msg.get("user_id"), msg.get("group_id"), msg.get("new_name")
                if not new_name:
                    resp = {"status": "fail", "msg": "新组名不能为空"}
                    conn.send(json.dumps(resp).encode()); continue
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute(
                        "UPDATE friend_groups SET group_name=%s WHERE id=%s AND user_id=%s",
                        (new_name, gid, uid))
                    db.commit()
                    resp = {"status": "success", "msg": "重命名成功"}
                conn.send(json.dumps(resp).encode())

            elif action == "delete_group":
                uid, gid = msg.get("user_id"), msg.get("group_id")
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute("DELETE FROM friend_groups WHERE id=%s AND user_id=%s", (gid, uid))
                    db.commit()
                    resp = {"status": "success", "msg": "删除成功"}
                conn.send(json.dumps(resp).encode())

            elif action == "move_friend_to_group":
                uid, fid, gid = msg.get("user_id"), msg.get("friend_id"), msg.get("group_id")  # None 表示移出
                with db_connection() as db:
                    cursor = db.cursor()
                    # 找 friendship_id（只取“我发起”的那一半）
                    cursor.execute(
                        "SELECT id FROM friendships WHERE user_id=%s AND friend_id=%s AND status='accepted'",
                        (uid, fid))
                    row = cursor.fetchone()
                    if not row:
                        resp = {"status": "fail", "msg": "不是好友"}
                        conn.send(json.dumps(resp).encode()); continue
                    fs_id = row[0]
                    # 先清旧分组
                    cursor.execute("DELETE FROM friend_group_members WHERE friendship_id=%s", (fs_id,))
                    if gid:  # 再插入新分组
                        cursor.execute(
                            "INSERT INTO friend_group_members (group_id,friendship_id) VALUES (%s,%s)",
                            (gid, fs_id))
                    db.commit()
                    resp = {"status": "success", "msg": "移动成功"}
                conn.send(json.dumps(resp).encode())

            # --------------- 退出 ---------------
            elif action == "logout":
                uid = msg.get("user_id")
                with db_connection() as db:
                    cursor = db.cursor()
                    cursor.execute("UPDATE chat_users SET online=0 WHERE id=%s", (uid,))
                    db.commit()
                    resp = {"status": "success"}
                conn.send(json.dumps(resp).encode())
                break

            else:
                resp = {"status": "fail", "msg": "未知操作"}
                conn.send(json.dumps(resp).encode())

    except Exception as e:
        print(f"Client error ({addr}): {e}")
    finally:
        conn.close()
        print(f"Connection closed for {addr}")


# ---------- 启动 ----------
def main():
    HOST, PORT = "127.0.0.1", 5000
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind((HOST, PORT))
    server.listen()
    print(f"Server running on {HOST}:{PORT}")
    while True:
        conn, addr = server.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    main()