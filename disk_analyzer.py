import sys
import os
import threading
from datetime import datetime
import logging
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTreeView, QPushButton, QComboBox, QLabel,
    QProgressBar, QMenu, QMessageBox
)
from PyQt6.QtCore import (
    Qt, QModelIndex, QThread, pyqtSignal, QAbstractTableModel
)
from PyQt6.QtGui import QFont, QBrush, QColor


class DirectoryScanner(QThread):
    """后台目录扫描线程"""
    scan_progress = pyqtSignal(str, int, int)  # 当前路径, 文件数, 文件夹数
    scan_complete = pyqtSignal(dict)  # 扫描结果
    scan_cancelled = pyqtSignal()  # 扫描取消信号
    scan_error = pyqtSignal(str)  # 扫描错误信号

    def __init__(self, root_path):
        super().__init__()
        self.root_path = root_path
        self.cancelled = False
        self.total_files = 0
        self.total_folders = 0
        self.logger = logging.getLogger(__name__)

    def run(self):
        """线程执行函数"""
        try:
            self.logger.info(f"Starting scan for: {self.root_path}")
            result = self.scan_directory(self.root_path)
            if not self.cancelled:
                self.logger.info(f"Scan completed for: {self.root_path}")
                self.scan_complete.emit(result)
            else:
                self.logger.info(f"Scan cancelled for: {self.root_path}")
                self.scan_cancelled.emit()
        except Exception as e:
            self.logger.exception(f"Scan failed for: {self.root_path}")
            self.scan_error.emit(f"扫描过程中发生错误: {str(e)}")

    def scan_directory(self, path):
        """迭代扫描目录（避免递归深度问题）"""
        if self.cancelled:
            self.logger.debug(f"Scan cancelled for path: {path}")
            return None

        # 根目录结果
        root_result = {
            'size': 0,
            'files': 0,
            'folders': 0,
            'children': {},
            'last_modified': None,
            'permission_denied': False
        }

        try:
            # 检查根目录是否有访问权限
            stat = os.stat(path)
            root_result['last_modified'] = datetime.fromtimestamp(stat.st_mtime)
        except PermissionError:
            self.logger.warning(f"Permission denied for root directory: {path}")
            return {
                'size': 0,
                'files': 0,
                'folders': 0,
                'children': {},
                'last_modified': None,
                'permission_denied': True
            }

        # 栈结构用于迭代扫描：(当前路径, 父结果字典, 父路径)
        stack = [(path, root_result, None)]

        self.logger.debug(f"Starting iterative scan for: {path}")

        while stack and not self.cancelled:
            current_path, parent_result, parent_full_path = stack.pop()

            self.logger.debug(f"Scanning directory: {current_path}")

            try:
                # 获取目录内容
                items = os.listdir(current_path)
                self.logger.debug(f"Found {len(items)} items in: {current_path}")

                for item in items:
                    if self.cancelled:
                        self.logger.debug(f"Scan cancelled while processing item: {item} in {current_path}")
                        return None

                    item_path = os.path.join(current_path, item)

                    try:
                        # 获取文件/文件夹信息
                        stat = os.stat(item_path)
                        item_size = stat.st_size
                        item_modified = datetime.fromtimestamp(stat.st_mtime)

                        if os.path.isdir(item_path):
                            # 文件夹：创建临时结果并加入栈
                            folder_result = {
                                'size': 0,
                                'files': 0,
                                'folders': 0,
                                'children': {},
                                'last_modified': item_modified,
                                'permission_denied': False
                            }

                            # 添加到父结果的子节点
                            parent_result['children'][item] = folder_result

                            self.total_folders += 1
                            self.scan_progress.emit(item_path, self.total_files, self.total_folders)

                            # 将子目录加入栈，继续扫描
                            stack.append((item_path, folder_result, current_path))

                        else:
                            # 文件：直接统计
                            parent_result['files'] += 1
                            parent_result['size'] += item_size
                            self.total_files += 1
                            self.scan_progress.emit(item_path, self.total_files, self.total_folders)

                        # 更新父目录的最后修改时间
                        if parent_result['last_modified'] is None or item_modified > parent_result['last_modified']:
                            parent_result['last_modified'] = item_modified

                    except PermissionError:
                        # 无访问权限的项目
                        self.logger.debug(f"Permission denied for: {item_path}")
                        permission_result = {
                            'size': 0,
                            'files': 0,
                            'folders': 0,
                            'children': {},
                            'last_modified': None,
                            'permission_denied': True
                        }
                        parent_result['children'][item] = permission_result
                    except Exception as e:
                        # 其他错误，跳过该项目
                        self.logger.warning(f"Skipping item {item_path} due to error: {str(e)}")
                        continue

            except PermissionError:
                # 目录无访问权限
                self.logger.warning(f"Permission denied for directory: {current_path}")
                if parent_full_path is None:
                    # 根目录无访问权限
                    return {
                        'size': 0,
                        'files': 0,
                        'folders': 0,
                        'children': {},
                        'last_modified': None,
                        'permission_denied': True
                    }
                else:
                    # 子目录无访问权限
                    permission_result = {
                        'size': 0,
                        'files': 0,
                        'folders': 0,
                        'children': {},
                        'last_modified': None,
                        'permission_denied': True
                    }
                    parent_result['children'][os.path.basename(current_path)] = permission_result
            except Exception as e:
                self.logger.exception(f"Error accessing directory {current_path}: {str(e)}")
                continue

        if self.cancelled:
            self.logger.debug(f"Scan cancelled for path: {path}")
            return None

        # 更新根目录的统计信息
        root_result['size'] = sum(child['size'] for child in root_result['children'].values())
        root_result['files'] = sum(child['files'] for child in root_result['children'].values())
        root_result['folders'] = len([child for child in root_result['children'].values() if not child.get('permission_denied', False)])

        # 记录扫描结果
        self.logger.debug(f"Completed iterative scan for directory: {path}")
        self.logger.debug(f"  Size: {root_result['size']} bytes")
        self.logger.debug(f"  Files: {root_result['files']}")
        self.logger.debug(f"  Folders: {root_result['folders']}")
        self.logger.debug(f"  Last modified: {root_result['last_modified']}")

        return root_result

    def cancel(self):
        """取消扫描"""
        self.cancelled = True


class DiskSpaceModel(QAbstractTableModel):
    """磁盘空间数据模型"""
    def __init__(self):
        super().__init__()
        self.root = None
        self.headers = ["名称", "路径", "大小", "文件数", "文件夹数", "最后修改"]

    def set_data(self, root_path, data):
        """设置模型数据"""
        self.root = {
            'name': os.path.basename(root_path) or root_path,
            'path': root_path,
            **data
        }
        self.layoutChanged.emit()

    def columnCount(self, parent=QModelIndex()):
        """返回列数"""
        return len(self.headers)

    def rowCount(self, parent=QModelIndex()):
        """返回行数"""
        if parent.isValid():
            item = parent.internalPointer()
            return len(item['children'])
        return 1 if self.root else 0

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        """返回数据"""
        if not index.isValid() or not self.root:
            return None

        item = self.get_item(index)

        if role == Qt.ItemDataRole.DisplayRole:
            column = index.column()
            # 添加防御性检查，确保item包含必要的键
            if not all(key in item for key in ['name', 'path', 'size', 'files', 'folders']):
                # self.logger.error(f"Invalid item structure: {item}")
                return "-"

            if column == 0:
                return item['name']
            elif column == 1:
                return item['path']
            elif column == 2:
                return self.format_size(item['size'])
            elif column == 3:
                return item['files']
            elif column == 4:
                return item['folders']
            elif column == 5:
                if item.get('last_modified'):
                    return item['last_modified'].strftime("%Y-%m-%d %H:%M:%S")
                return "-"

        elif role == Qt.ItemDataRole.ForegroundRole:
            if item.get('permission_denied', False):
                return QBrush(QColor(128, 128, 128))  # 灰色表示无权限

        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        """返回表头数据"""
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return None

    def index(self, row, column, parent=QModelIndex()):
        """创建索引"""
        if not self.hasIndex(row, column, parent):
            return QModelIndex()

        if not parent.isValid():
            parent_item = self.root
        else:
            parent_item = parent.internalPointer()

        child_items = list(parent_item['children'].items())
        if row < len(child_items):
            child_name, child_data = child_items[row]
            child_item = {
                'name': child_name,
                'path': os.path.join(parent_item['path'], child_name),
                **child_data
            }
            return self.createIndex(row, column, child_item)

        return QModelIndex()

    def parent(self, index):
        """返回父索引"""
        if not index.isValid():
            return QModelIndex()

        child_item = index.internalPointer()
        parent_path = os.path.dirname(child_item['path'])

        # 如果是根目录的直接子项
        if parent_path == self.root['path']:
            return QModelIndex()

        # 查找父项
        parent_item = self.find_parent(child_item, self.root)
        if parent_item:
            # 获取父项在其 own parent 中的行号
            grandparent_path = os.path.dirname(parent_item['path'])
            if grandparent_path == self.root['path']:
                grandparent_item = self.root
            else:
                grandparent_item = self.find_parent(parent_item, self.root)

            if grandparent_item:
                child_items = list(grandparent_item['children'].items())
                for i, (name, data) in enumerate(child_items):
                    if os.path.join(grandparent_item['path'], name) == parent_item['path']:
                        return self.createIndex(i, 0, parent_item)

        return QModelIndex()

    def find_parent(self, child_item, parent_candidate):
        """查找父项"""
        if child_item['path'] == self.root['path']:
            return None

        child_path = child_item['path']
        for name, data in parent_candidate['children'].items():
            candidate_path = os.path.join(parent_candidate['path'], name)
            if candidate_path == child_path:
                return parent_candidate
            elif child_path.startswith(candidate_path + os.sep):
                result = self.find_parent(child_item, {
                    'name': name,
                    'path': candidate_path,
                    **data
                })
                if result:
                    return result
        return None

    def hasChildren(self, parent=QModelIndex()):
        """返回是否有子项"""
        if not parent.isValid():
            return True  # 根项有子项
        item = parent.internalPointer()
        return len(item['children']) > 0

    def get_item(self, index):
        """获取索引对应的项"""
        if not index.isValid():
            return self.root
        return index.internalPointer()

    @staticmethod
    def format_size(size):
        """格式化文件大小"""
        if size < 1024:
            return f"{size} B"
        elif size < 1024 * 1024:
            return f"{size / 1024:.2f} KB"
        elif size < 1024 * 1024 * 1024:
            return f"{size / (1024 * 1024):.2f} MB"
        else:
            return f"{size / (1024 * 1024 * 1024):.2f} GB"


class DiskAnalyzer(QMainWindow):
    """主应用窗口"""
    def __init__(self):
        super().__init__()
        self.setWindowTitle("磁盘空间分析工具")
        self.setGeometry(100, 100, 1200, 800)

        self.scanner = None
        self.model = DiskSpaceModel()
        self.logger = logging.getLogger(__name__)

        self.init_ui()
        self.load_drives()

    def init_ui(self):
        """初始化界面"""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # 主布局
        main_layout = QVBoxLayout(central_widget)

        # 顶部控制面板
        control_layout = QHBoxLayout()

        # 磁盘选择
        self.drive_combo = QComboBox()
        self.drive_combo.setFont(QFont("Arial", 10))
        control_layout.addWidget(QLabel("选择磁盘:"))
        control_layout.addWidget(self.drive_combo)
        control_layout.addSpacing(20)

        # 扫描按钮
        self.scan_button = QPushButton("开始扫描")
        self.scan_button.setFont(QFont("Arial", 10))
        self.scan_button.clicked.connect(self.start_scan)
        control_layout.addWidget(self.scan_button)

        # 取消按钮
        self.cancel_button = QPushButton("取消扫描")
        self.cancel_button.setFont(QFont("Arial", 10))
        self.cancel_button.clicked.connect(self.cancel_scan)
        self.cancel_button.setEnabled(False)
        control_layout.addWidget(self.cancel_button)

        control_layout.addStretch()

        main_layout.addLayout(control_layout)

        # 进度显示
        self.progress_layout = QHBoxLayout()
        self.current_path_label = QLabel("当前路径: -")
        self.current_path_label.setFont(QFont("Arial", 9))
        self.progress_layout.addWidget(self.current_path_label)

        self.file_count_label = QLabel("文件数: 0")
        self.file_count_label.setFont(QFont("Arial", 9))
        self.progress_layout.addWidget(self.file_count_label)

        self.folder_count_label = QLabel("文件夹数: 0")
        self.folder_count_label.setFont(QFont("Arial", 9))
        self.progress_layout.addWidget(self.folder_count_label)

        main_layout.addLayout(self.progress_layout)

        # 进度条
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)  # 不确定进度
        self.progress_bar.setVisible(False)
        main_layout.addWidget(self.progress_bar)

        # 树形视图
        self.tree_view = QTreeView()
        self.tree_view.setModel(self.model)
        self.tree_view.setFont(QFont("Arial", 9))
        self.tree_view.setAlternatingRowColors(True)
        self.tree_view.setSelectionBehavior(QTreeView.SelectionBehavior.SelectRows)
        self.tree_view.doubleClicked.connect(self.on_double_click)

        # 设置列宽
        self.tree_view.setColumnWidth(0, 200)
        self.tree_view.setColumnWidth(1, 300)
        self.tree_view.setColumnWidth(2, 100)
        self.tree_view.setColumnWidth(3, 80)
        self.tree_view.setColumnWidth(4, 80)
        self.tree_view.setColumnWidth(5, 150)

        # 右键菜单
        self.tree_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree_view.customContextMenuRequested.connect(self.on_context_menu)

        main_layout.addWidget(self.tree_view)

    def load_drives(self):
        """加载本地磁盘"""
        try:
            import ctypes
            from ctypes import wintypes

            self.logger.info("Loading local fixed drives...")

            # 获取所有逻辑驱动器
            drives = []
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for letter in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
                if bitmask & 1:
                    drive_path = f"{letter}:\\"
                    # 检查是否为固定磁盘
                    drive_type = ctypes.windll.kernel32.GetDriveTypeW(drive_path)
                    if drive_type == 3:  # DRIVE_FIXED
                        drives.append(drive_path)
                        self.logger.debug(f"Found fixed drive: {drive_path}")
                bitmask >>= 1

            self.drive_combo.addItems(drives)
            self.logger.info(f"Loaded {len(drives)} fixed drives")

        except Exception as e:
            self.logger.exception("Failed to load drives")
            QMessageBox.critical(self, "错误", f"无法获取磁盘列表: {str(e)}")

    def start_scan(self):
        """开始扫描"""
        selected_drive = self.drive_combo.currentText()
        if not selected_drive:
            QMessageBox.warning(self, "警告", "请先选择一个磁盘")
            return

        # 清除之前的结果
        self.model.set_data(selected_drive, {
            'size': 0,
            'files': 0,
            'folders': 0,
            'children': {},
            'last_modified': None,
            'permission_denied': False
        })

        # 禁用扫描按钮，启用取消按钮
        self.scan_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.drive_combo.setEnabled(False)
        self.progress_bar.setVisible(True)

        # 重置进度显示
        self.current_path_label.setText("当前路径: 初始化...")
        self.file_count_label.setText("文件数: 0")
        self.folder_count_label.setText("文件夹数: 0")

        # 启动扫描线程
        self.scanner = DirectoryScanner(selected_drive)
        self.scanner.scan_progress.connect(self.on_scan_progress)
        self.scanner.scan_complete.connect(self.on_scan_complete)
        self.scanner.scan_cancelled.connect(self.on_scan_cancelled)
        self.scanner.scan_error.connect(self.on_scan_error)
        self.scanner.start()

        self.logger.info(f"Started scanning drive: {selected_drive}")

    def cancel_scan(self):
        """取消扫描"""
        if self.scanner:
            self.scanner.cancel()

    def on_scan_progress(self, current_path, files, folders):
        """扫描进度更新"""
        self.current_path_label.setText(f"当前路径: {current_path}")
        self.file_count_label.setText(f"文件数: {files}")
        self.folder_count_label.setText(f"文件夹数: {folders}")

    def on_scan_complete(self, data):
        """扫描完成"""
        selected_drive = self.drive_combo.currentText()
        self.model.set_data(selected_drive, data)

        # 恢复按钮状态
        self.scan_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.drive_combo.setEnabled(True)
        self.progress_bar.setVisible(False)

        # 更新最终统计
        total_files = data.get('files', 0)
        total_folders = data.get('folders', 0)
        total_size = data.get('size', 0)

        self.file_count_label.setText(f"文件数: {total_files}")
        self.folder_count_label.setText(f"文件夹数: {total_folders}")

        self.logger.info(f"Scan completed for drive: {selected_drive}")
        self.logger.info(f"  Total files: {total_files}")
        self.logger.info(f"  Total folders: {total_folders}")
        self.logger.info(f"  Total size: {total_size} bytes")

        QMessageBox.information(self, "扫描完成", "磁盘扫描已完成！")

    def on_scan_error(self, error_message):
        """扫描错误处理"""
        self.logger.error(f"Scan error: {error_message}")

        # 恢复按钮状态
        self.scan_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.drive_combo.setEnabled(True)
        self.progress_bar.setVisible(False)

        self.current_path_label.setText("当前路径: -")

        QMessageBox.critical(self, "扫描错误", error_message)

    def on_scan_cancelled(self):
        """扫描被取消"""
        self.logger.info("Scan cancelled by user")

        # 恢复按钮状态
        self.scan_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.drive_combo.setEnabled(True)
        self.progress_bar.setVisible(False)

        self.current_path_label.setText("当前路径: -")

        QMessageBox.information(self, "扫描取消", "磁盘扫描已被用户取消！")

    def on_double_click(self, index):
        """双击打开文件夹"""
        item = self.model.get_item(index)
        if os.path.isdir(item['path']) and not item.get('permission_denied', False):
            try:
                os.startfile(item['path'])
            except Exception as e:
                QMessageBox.critical(self, "错误", f"无法打开文件夹: {str(e)}")

    def on_context_menu(self, point):
        """右键菜单"""
        index = self.tree_view.indexAt(point)
        if not index.isValid():
            return

        item = self.model.get_item(index)
        menu = QMenu()

        # 如果是文件，添加"打开所在文件夹"选项
        if os.path.isfile(item['path']):
            open_folder_action = menu.addAction("打开所在文件夹")
            open_folder_action.triggered.connect(lambda: self.open_file_location(item['path']))

        # 如果是文件夹且有权限，添加"打开文件夹"选项
        if os.path.isdir(item['path']) and not item.get('permission_denied', False):
            open_folder_action = menu.addAction("打开文件夹")
            open_folder_action.triggered.connect(lambda: self.open_folder(item['path']))

        menu.exec(self.tree_view.viewport().mapToGlobal(point))

    def open_folder(self, path):
        """打开文件夹"""
        try:
            os.startfile(path)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法打开文件夹: {str(e)}")

    def open_file_location(self, file_path):
        """打开文件所在文件夹"""
        try:
            folder_path = os.path.dirname(file_path)
            os.startfile(folder_path)
        except Exception as e:
            QMessageBox.critical(self, "错误", f"无法打开文件位置: {str(e)}")


def setup_logging():
    """设置日志系统"""
    log_dir = os.path.join(os.path.expanduser("~"), "DiskAnalyzerLogs")
    os.makedirs(log_dir, exist_ok=True)

    log_file = os.path.join(log_dir, f"disk_analyzer_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")

    logging.basicConfig(
        level=logging.DEBUG,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_file, encoding='utf-8'),
            logging.StreamHandler(sys.stdout)
        ]
    )

def main():
    """主函数"""
    # 设置日志
    setup_logging()
    logger = logging.getLogger(__name__)

    try:
        app = QApplication(sys.argv)
        app.setApplicationName("磁盘空间分析工具")

        # 设置应用程序图标（如果有）
        # app.setWindowIcon(QIcon('icon.png'))

        window = DiskAnalyzer()
        window.show()

        logger.info("Application started successfully")
        sys.exit(app.exec())

    except Exception as e:
        logger.exception(f"Application crashed: {str(e)}")
        QMessageBox.critical(None, "程序崩溃", f"很抱歉，程序发生了意外错误。\n\n详细信息:\n{str(e)}\n\n日志文件已保存到用户目录的 DiskAnalyzerLogs 文件夹中。")
        sys.exit(1)


if __name__ == "__main__":
    main()