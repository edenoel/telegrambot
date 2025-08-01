import threading
import asyncio
import tempfile
import zipfile
import shutil
import re
import json
from pathlib import Path
from tkinter import Tk, Button, Label, filedialog, StringVar, Frame, LEFT, BOTH, X, CENTER
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
import httpx

# Configs do bot
GITHUB_REPO = "SteamAutoCracks/ManifestHub"
TOKEN = "6293094149:AAFr_dXG_Zwg6NcTICk8e-uHKY2N97o64uI"

download_base_dir = Path.home() / "Downloads"
user_paths = {}
bot_running = False
bot_thread = None

# === FUNÇÕES DO BOT ===

async def download_file(client, url, dest_path):
    try:
        r = await client.get(url, timeout=30, follow_redirects=True)
        r.raise_for_status()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(r.content)
        print(f"Arquivo baixado: {dest_path}")
        return True
    except Exception as e:
        print(f"Erro download_file: {e}")
        return False

async def baixar_manifest_lua(client, appid, temp_dir):
    lua_url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/lua/{appid}.lua"
    lua_path = temp_dir / f"{appid}.lua"
    success = await download_file(client, lua_url, lua_path)
    if not success:
        return None, []
    with open(lua_path, "r", encoding="utf-8") as f:
        content = f.read()
    manifests = re.findall(r'setManifestid\((\d+),"([^"]+)"\)', content)
    manifest_paths = []
    for depot_id, manifest_id in manifests:
        manifest_url = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/manifest/{depot_id}_{manifest_id}.manifest"
        manifest_path = temp_dir / f"{depot_id}_{manifest_id}.manifest"
        ok = await download_file(client, manifest_url, manifest_path)
        if ok:
            manifest_paths.append(manifest_path)
    return lua_path, manifest_paths

def mover_arquivos(lua_path, manifest_paths, base_dir):
    base_dir = Path(base_dir).resolve()
    stplug = base_dir / "config/stplug-in"
    depot = base_dir / "config/depotcache"
    stplug.mkdir(parents=True, exist_ok=True)
    depot.mkdir(parents=True, exist_ok=True)
    if lua_path:
        shutil.move(str(lua_path), stplug / lua_path.name)
        print(f"Movido {lua_path.name} para {stplug}")
    for mp in manifest_paths:
        shutil.move(str(mp), depot / mp.name)
        print(f"Movido {mp.name} para {depot}")

async def baixar_zip_extrair(client, appid, base_dir):
    url = f"https://codeload.github.com/{GITHUB_REPO}/zip/refs/heads/{appid}"
    try:
        r = await client.get(url, timeout=60, follow_redirects=True)
        r.raise_for_status()
        with tempfile.TemporaryDirectory() as tmp:
            zip_path = Path(tmp) / f"{appid}.zip"
            with open(zip_path, "wb") as f:
                f.write(r.content)
            with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                zip_ref.extractall(tmp)
            extracted_folder = Path(tmp) / f"ManifestHub-{appid}"
            base_dir = Path(base_dir).resolve()
            for file in extracted_folder.rglob("*"):
                if file.suffix == ".lua":
                    dest = base_dir / "config/stplug-in" / file.name
                elif file.suffix == ".manifest":
                    dest = base_dir / "config/depotcache" / file.name
                else:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(file), dest)
                print(f"Movido {file.name} para {dest.parent}")
        return True
    except Exception as e:
        print(f"Erro ao baixar e extrair ZIP: {e}")
        return False

async def executar_download(appid, base_dir):
    print(f"Iniciando download do AppID {appid} na pasta {base_dir}")
    temp_dir = Path("temp")
    temp_dir.mkdir(exist_ok=True)
    try:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            lua_path, manifests = await baixar_manifest_lua(client, appid, temp_dir)
            if lua_path:
                mover_arquivos(lua_path, manifests, base_dir)
            ok = await baixar_zip_extrair(client, appid, base_dir)
        return ok
    except Exception as e:
        print(f"Erro executar_download: {e}")
        return False

# Handlers do Telegram
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 Bem-vindo ao ED steam BOT!\n\n"
        "Use:\n"
        "/setpath <caminho> - para definir onde salvar os arquivos\n"
        "/baixar <AppID> - para baixar os arquivos do AppID\n"
    )

async def setpath_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Por favor, envie o caminho após o comando.\nEx: /setpath D:/MeusJogos")
        return
    path = " ".join(context.args)
    p = Path(path)
    if not p.exists() or not p.is_dir():
        await update.message.reply_text("Caminho inválido ou não existe.")
        return
    chat_id = update.effective_chat.id
    user_paths[chat_id] = str(p.resolve())
    await update.message.reply_text(f"Caminho salvo: {user_paths[chat_id]}")

async def baixar_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Por favor, envie o AppID após o comando, ex: /baixar 123456")
        return
    appid = context.args[0]
    if not appid.isdigit():
        await update.message.reply_text("AppID inválido! Use apenas números.")
        return
    chat_id = update.effective_chat.id
    base_dir = user_paths.get(chat_id, download_base_dir)
    print(f"Usando pasta para download: {base_dir}")
    msg = await update.message.reply_text(f"Iniciando download para AppID {appid} no diretório:\n{base_dir}\nAguarde...")
    sucesso = await executar_download(appid, base_dir)
    if sucesso:
        await msg.edit_text(f"✅ Download e instalação do AppID {appid} concluídos com sucesso!")
    else:
        await msg.edit_text(f"❌ Erro ao baixar os arquivos para o AppID {appid}.")

def start_bot():
    global bot_running
    asyncio.set_event_loop(asyncio.new_event_loop())
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("setpath", setpath_command))
    app.add_handler(CommandHandler("baixar", baixar_command))
    print("✅ Bot iniciado...")
    bot_running = True
    app.run_polling()

# === INTERFACE MAIS LEGAL ===

import tkinter as tk
from tkinter import font, PhotoImage

def ligar_bot():
    global bot_thread, bot_running
    if not bot_running:
        bot_thread = threading.Thread(target=start_bot, daemon=True)
        bot_thread.start()
        status_var.set("🟢 Bot ligado")
        status_label.config(fg="#00FF00")
    else:
        status_var.set("⚠️ Bot já está rodando.")

def desligar_bot():
    global bot_running
    if bot_running:
        status_var.set("🔴 Para desligar, feche a janela ou Ctrl+C no terminal.")
        status_label.config(fg="#FF3300")
    else:
        status_var.set("🔴 Bot já está desligado.")
        status_label.config(fg="#FF3300")

def escolher_pasta():
    global download_base_dir, user_paths
    path = filedialog.askdirectory()
    if path:
        download_base_dir = Path(path).resolve()
        pasta_var.set(f"Pasta de download: {download_base_dir}")
        print(f"Pasta alterada para: {download_base_dir}")

root = tk.Tk()
root.title("🛠️ ED steam Bot Controller")
root.geometry("420x280")
root.configure(bg="#222222")

# Fonte legal
title_font = font.Font(family="Segoe UI", size=18, weight="bold")
button_font = font.Font(family="Segoe UI", size=12)
label_font = font.Font(family="Segoe UI", size=12)

# Frame para organizar conteúdo centralizado
frame = tk.Frame(root, bg="#222222")
frame.pack(expand=True, fill=tk.BOTH, padx=20, pady=20)

title_label = tk.Label(frame, text="ED Steam BOT", fg="#FF69B4", bg="#222222", font=title_font)
title_label.pack(pady=(0, 15))

status_var = StringVar(value="🔴 Bot parado")
status_label = tk.Label(frame, textvariable=status_var, fg="#FF3300", bg="#222222", font=label_font)
status_label.pack(pady=5)

# Botões com emojis para ícones
btn_ligar = tk.Button(frame, text="🔌 Ligar Bot", font=button_font, bg="#444444", fg="white", relief="raised",
                      activebackground="#FF69B4", activeforeground="white", command=ligar_bot)
btn_ligar.pack(fill=X, pady=5)

btn_desligar = tk.Button(frame, text="❌ Desligar Bot", font=button_font, bg="#444444", fg="white", relief="raised",
                         activebackground="#FF69B4", activeforeground="white", command=desligar_bot)
btn_desligar.pack(fill=X, pady=5)

btn_pasta = tk.Button(frame, text="📂 Escolher Pasta", font=button_font, bg="#444444", fg="white", relief="raised",
                      activebackground="#FF69B4", activeforeground="white", command=escolher_pasta)
btn_pasta.pack(fill=X, pady=5)

pasta_var = StringVar(value=f"Pasta de download: {download_base_dir}")
pasta_label = tk.Label(frame, textvariable=pasta_var, fg="white", bg="#222222", font=label_font, wraplength=380)
pasta_label.pack(pady=15)

root.mainloop()
