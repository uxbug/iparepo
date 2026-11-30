import json
import os
import re
import subprocess
import urllib.request
from urllib.error import HTTPError

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN")
MY_REPO = os.environ.get("GITHUB_REPOSITORY")
RELEASE_TAG = "mirror"


def fetch_latest_release(repo):
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "SideStore-Mirror"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as e:
        print(f"获取 {repo} 失败: HTTP {e.code}")
        return None


def ensure_mirror_release():
    check = subprocess.run(
        ["gh", "release", "view", RELEASE_TAG, "--json", "assets"],
        capture_output=True, text=True
    )
    if check.returncode != 0:
        print(f"未找到 {RELEASE_TAG} Release，正在创建...")
        subprocess.run(
            ["gh", "release", "create", RELEASE_TAG, "--title", "IPA 镜像库", "--notes", "自动转存的 IPA 文件，防止上游删库"],
            check=True
        )
        return set()

    assets = json.loads(check.stdout).get("assets", [])
    return {a["name"] for a in assets}


def sanitize_filename(name):
    """只保留字母、数字、点、横杠和下划线，避免 GitHub 上传时自动改名"""
    return re.sub(r"[^a-zA-Z0-9._-]", "_", name)


def main():
    with open("apps_config.json", "r", encoding="utf-8") as f:
        config = json.load(f)

    # 读取现有的 source.json
    existing_apps = {}
    if os.path.exists("source.json"):
        with open("source.json", "r", encoding="utf-8") as f:
            old_data = json.load(f)
            for item in old_data.get("apps", []):
                existing_apps[item["bundleIdentifier"]] = item

    existing_assets = ensure_mirror_release()

    source_data = {
        "name": config["sourceName"],
        "identifier": config["sourceIdentifier"],
        "apps": [],
        "news": []
    }

    for app in config["apps"]:
        bundle_id = app["bundleIdentifier"]
        release = fetch_latest_release(app["repo"])

        # 如果上游仓库被删或请求失败，保留旧记录
        if not release:
            if bundle_id in existing_apps:
                print(f"上游 {app['repo']} 无法访问，保留本地镜像记录。")
                source_data["apps"].append(existing_apps[bundle_id])
            continue

        ipa_asset = next(
            (a for a in release.get("assets", []) if a["name"].lower().endswith(".ipa")),
            None
        )
        if not ipa_asset:
            print(f"{app['repo']} 最新 Release 中未找到 .ipa 文件")
            if bundle_id in existing_apps:
                source_data["apps"].append(existing_apps[bundle_id])
            continue

        version_str = release.get("tag_name", "1.0.0").lstrip("vV")
        target_filename = sanitize_filename(f"{app['name']}_{version_str}.ipa")

        # 如果Release里还没有，则下载并上传
        if target_filename not in existing_assets:
            print(f"发现新版本，正在转存: {target_filename}")
            subprocess.run(["curl", "-fsSL", "-o", target_filename, ipa_asset["browser_download_url"]], check=True)
            subprocess.run(["gh", "release", "upload", RELEASE_TAG, target_filename, "--clobber"], check=True)
            os.remove(target_filename)  # 上传后删除临时文件
            existing_assets.add(target_filename)
        else:
            print(f"{target_filename} 已存在于镜像库，跳过转存。")

        # 生成下载地址
        my_download_url = f"https://github.com/{MY_REPO}/releases/download/{RELEASE_TAG}/{target_filename}"

        app_entry = {
            "name": app["name"],
            "bundleIdentifier": bundle_id,
            "developerName": app["developerName"],
            "localizedDescription": app.get("localizedDescription", ""),
            "iconURL": app.get("iconURL", ""),
            "versions": [
                {
                    "version": version_str,
                    "date": release.get("published_at"),
                    "localizedDescription": release.get("body") or "常规更新",
                    "downloadURL": my_download_url,
                    "size": ipa_asset["size"]
                }
            ]
        }
        source_data["apps"].append(app_entry)

    with open("source.json", "w", encoding="utf-8") as f:
        json.dump(source_data, f, ensure_ascii=False, indent=2)
    print("source.json 更新成功！")


if __name__ == "__main__":
    main()
