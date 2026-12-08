#include "mainwindow.h"
#include "migrationview.h"
#include "backends.h"

#include <QLinearGradient>
#include <QPainterPath>
#include <QRegularExpression>
#include <QStringList>
#include <QStyle>
#include <cmath>

#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QFile>
#include <QFont>
#include <QFrame>
#include <QGroupBox>
#include <QGridLayout>
#include <QHeaderView>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QPainter>
#include <QPlainTextEdit>
#include <QScrollArea>
#include <QProgressBar>
#include <QPushButton>
#include <QScrollBar>
#include <QSpinBox>
#include <QTableWidget>
#include <QTableWidgetItem>
#include <QTimer>
#include <QVBoxLayout>

#include <algorithm>
#include <utility>
#include <vector>

// ---------------- 吞吐折线图 ----------------
class SparkChart : public QWidget {
 public:
  explicit SparkChart(QWidget* parent = nullptr) : QWidget(parent) {
    setMinimumHeight(130);
    setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
  }

  void setData(const std::vector<std::pair<double, int64_t>>& data) {
    data_ = data;
    update();
  }

 protected:
  void paintEvent(QPaintEvent*) override {
    QPainter g(this);
    g.setRenderHint(QPainter::Antialiasing, true);
    g.fillRect(rect(), QColor("#0e1527"));

    g.setPen(QColor("#1b2740"));
    for (int i = 0; i <= 4; ++i) {
      const int y = 10 + (height() - 30) * i / 4;
      g.drawLine(0, y, width(), y);
    }

    if (data_.size() < 2) {
      g.setPen(QColor("#8b9bb4"));
      g.drawText(10, 22, QStringLiteral("等待采样…"));
      return;
    }

    std::vector<double> pts;
    pts.reserve(data_.size());
    for (size_t i = 1; i < data_.size(); ++i) {
      const double dt = data_[i].first - data_[i - 1].first;
      const double dr = (double)(data_[i].second - data_[i - 1].second);
      pts.push_back(dt > 0 ? dr / dt : 0.0);
    }

    double mx = 1.0;
    for (double v : pts) mx = std::max(mx, v);
    mx *= 1.15;

    const int pad = 10;
    const int W = width() - 2 * pad;
    const int H = height() - 30;

    QPainterPath path;
    for (size_t i = 0; i < pts.size(); ++i) {
      const double x = pad + (double)W * i / std::max<size_t>(1, pts.size() - 1);
      const double y = 10 + H - H * (pts[i] / mx);
      if (i == 0) path.moveTo(x, y); else path.lineTo(x, y);
    }

    QPainterPath fill = path;
    fill.lineTo(pad + W, 10 + H);
    fill.lineTo(pad, 10 + H);
    fill.closeSubpath();

    QLinearGradient grad(0, 0, 0, 10 + H);
    grad.setColorAt(0, QColor(76, 201, 240, 70));
    grad.setColorAt(1, QColor(76, 201, 240, 0));
    g.fillPath(fill, grad);

    g.setPen(QPen(QColor("#4cc9f0"), 2));
    g.drawPath(path);

    g.setPen(QColor("#8b9bb4"));
    g.drawText(pad, 14, QString::number((long long)mx) + " r/s");
  }

 private:
  std::vector<std::pair<double, int64_t>> data_;
};

// ---------------- 工具 ----------------
namespace {

QLabel* makeValueLabel(QWidget* parent) {
  auto* l = new QLabel("—", parent);
  l->setStyleSheet("font-size:22px;font-weight:700;font-family:Menlo,monospace;");
  return l;
}

QFrame* makeCard(const QString& title, QLabel* value, QWidget* parent) {
  auto* f = new QFrame(parent);
  f->setObjectName("card");
  auto* v = new QVBoxLayout(f);
  v->setContentsMargins(12, 10, 12, 10);
  v->setSpacing(4);
  auto* t = new QLabel(title, f);
  t->setStyleSheet("color:#8b9bb4;font-size:12px;");
  v->addWidget(t);
  v->addWidget(value);
  return f;
}

QString fmtNum(long long v) {
  return QString::number(v).replace(QRegularExpression("(\\d)(?=(\\d{3})+(?!\\d))"), "\\1,");
}

QString fmtDur(double s) {
  if (!(s > 0) || !std::isfinite(s)) return QStringLiteral("—");
  const int t = (int)s;
  if (t < 60) return QString::number(t) + "s";
  if (t < 3600) return QString("%1m %2s").arg(t / 60).arg(t % 60, 2, 10, QChar('0'));
  return QString("%1h %2m").arg(t / 3600).arg((t % 3600) / 60, 2, 10, QChar('0'));
}

QString fmtBytes(long long b) {
  const char* u[] = {"B", "KB", "MB", "GB", "TB"};
  double v = (double)b;
  int i = 0;
  while (v >= 1024.0 && i < 4) { v /= 1024.0; ++i; }
  return QString::number(v, 'f', i == 0 ? 0 : 1) + " " + u[i];
}

}  // namespace

// ---------------- MainWindow ----------------
namespace {
struct ModePair { const char* mode; const char* s; const char* t; };
bool applyMode(mig::Options& o) {
  static const ModePair kModes[] = {
      {"sim", "sim", "sim"},
      {"mysql2pg", "mysql", "pg"},
      {"mysql2og", "mysql", "og"},
      {"pg2mysql", "pg", "mysql"},
      {"pg2og", "pg", "og"},
      {"og2pg", "og", "pg"},
      {"og2mysql", "og", "mysql"},
      {"mysql2mysql", "mysql", "mysql"},
      {"mysql", "mysql", "mysql"},
      {"postgres", "pg", "mysql"},
      {"opengauss", "og", "mysql"},
  };
  for (const auto& m : kModes) {
    if (o.mode == m.mode) {
      o.source_kind = m.s;
      o.target_kind = m.t;
      return true;
    }
  }
  return false;
}
}  // namespace

MainWindow::MainWindow(QWidget* parent) : QMainWindow(parent) {
  setWindowTitle("mini-migrator — 数据库迁移");
  buildUi();
  loadModuleConfig();

  timer_ = new QTimer(this);
  timer_->setInterval(400);
  connect(timer_, &QTimer::timeout, this, &MainWindow::onTick);
}

MainWindow::~MainWindow() {
  if (worker_.joinable()) worker_.detach();
}

QString MainWindow::findTypeMap() const {
  const QStringList cands = {"config/type_map.json", "../config/type_map.json",
                             "../../config/type_map.json"};
  for (const auto& p : cands) {
    if (QFile::exists(p)) return p;
  }
  return "config/type_map.json";
}

void MainWindow::appendLog(const QString& line) {
  log_->appendPlainText(line);
  log_->verticalScrollBar()->setValue(log_->verticalScrollBar()->maximum());
}

void MainWindow::buildUi() {
  setStyleSheet(R"(
    QMainWindow, QWidget { background:#0b1020; color:#e6edf3; font-size:13px; }
    QLabel#title { font-size:20px; font-weight:700; }
    QLabel#sub { color:#8b9bb4; }
    QLabel#badge { background:#1b2740; color:#8b9bb4; border:1px solid #22304d;
                   border-radius:10px; padding:4px 10px; }
    QLabel#badgeRun { background:rgba(76,201,240,0.15); color:#4cc9f0;
                      border:1px solid #2b6f8a; border-radius:10px; padding:4px 10px; }
    QLabel#badgeOk { background:rgba(61,220,151,0.15); color:#3ddc97;
                     border:1px solid #2b7a5c; border-radius:10px; padding:4px 10px; }
    QLabel#badgeErr { background:rgba(255,93,115,0.15); color:#ff5d73;
                      border:1px solid #8a2b3a; border-radius:10px; padding:4px 10px; }
    QFrame#card { background:#121a30; border:1px solid #22304d; border-radius:10px; }
    QLineEdit, QComboBox, QSpinBox { background:#121a30; border:1px solid #22304d;
      border-radius:6px; padding:5px 8px; color:#e6edf3; }
    QPushButton { background:#1f6feb; border:none; border-radius:8px;
                  padding:9px 20px; font-weight:600; }
    QPushButton:disabled { background:#1b2740; color:#6b7a94; }
    QProgressBar { background:#121a30; border:1px solid #22304d; border-radius:8px;
                   height:20px; text-align:center; }
    QProgressBar::chunk { background:#4cc9f0; border-radius:7px; }
    QTableWidget { background:#121a30; border:1px solid #22304d;
                   gridline-color:#1b2740; }
    QHeaderView::section { background:#0e1527; color:#8b9bb4; border:none; padding:6px; }
    QPlainTextEdit { background:#0e1527; border:1px solid #22304d; color:#b9c6da;
                     font-family:Menlo,monospace; font-size:12px; }
  )");

  auto* central = new QWidget;
  auto* root = new QVBoxLayout(central);
  root->setContentsMargins(16, 14, 16, 14);
  root->setSpacing(12);

  // 标题栏
  auto* head = new QHBoxLayout;
  auto* title = new QLabel("mini-migrator", central);
  title->setObjectName("title");
  auto* sub = new QLabel("数据库迁移 · 实时监控", central);
  sub->setObjectName("sub");
  head->addWidget(title);
  head->addWidget(sub);
  head->addStretch();
  phase_ = new QLabel("idle", central);
  phase_->setObjectName("badge");
  head->addWidget(phase_);
  root->addLayout(head);

  // 配置区
  auto* form = new QGridLayout;
  form->setHorizontalSpacing(10);
  form->setVerticalSpacing(8);

  // 连接参数：源/目标分别输入，不再要求用户拼 DSN。
  sourceType_ = new QComboBox(central);
  sourceType_->addItem("模拟 sim", "sim");
  sourceType_->addItem("MySQL", "mysql");
  sourceType_->addItem("PostgreSQL", "pg");
  sourceType_->addItem("openGauss", "og");
  sourceType_->addItem("SQL Server", "mssql");
  sourceType_->addItem("Oracle", "oracle");
  targetType_ = new QComboBox(central);
  targetType_->addItem("模拟 sim", "sim");
  targetType_->addItem("MySQL", "mysql");
  targetType_->addItem("PostgreSQL", "pg");
  targetType_->addItem("openGauss", "og");
  targetType_->addItem("SQL Server", "mssql");
  targetType_->addItem("Oracle", "oracle");

  rowsSpin_ = new QSpinBox(central);
  rowsSpin_->setRange(1, 100000000);
  rowsSpin_->setValue(600000);
  rowsSpin_->setSingleStep(10000);

  tablesSpin_ = new QSpinBox(central);
  tablesSpin_->setRange(1, 32);
  tablesSpin_->setValue(6);

  batchSpin_ = new QSpinBox(central);
  batchSpin_->setRange(1, 100000);
  batchSpin_->setValue(500);

  throttleSpin_ = new QSpinBox(central);
  throttleSpin_->setRange(0, 5000);
  throttleSpin_->setValue(120);
  throttleSpin_->setSuffix(" ms");

  workersSpin_ = new QSpinBox(central);
  workersSpin_->setRange(1, 32);
  workersSpin_->setValue(2);
  workersSpin_->setToolTip("并行迁移线程数（按表并行）");

  verifyChk_ = new QCheckBox("迁移后校验", central);
  verifyChk_->setChecked(true);

  verifyMode_ = new QComboBox(central);
  verifyMode_->addItem("本地优先（2MB）", "local");
  verifyMode_->addItem("远程优先（8MB）", "remote");
  verifyMode_->addItem("仅行数（最快）", "count_only");
  connect(verifyChk_, &QCheckBox::toggled, verifyMode_, &QComboBox::setEnabled);

  pgCdcChk_ = new QCheckBox("PostgreSQL CDC", central);
  repairChk_ = new QCheckBox("差异修复", central);
  metricsChk_ = new QCheckBox("Prometheus 指标", central);
  snapshotChk_ = new QCheckBox("一致性快照", central);
  resumeChk_ = new QCheckBox("断点续传", central);

  startBtn_ = new QPushButton("开始迁移", central);
  connect(startBtn_, &QPushButton::clicked, this, &MainWindow::onStart);

  int r = 0;
  form->addWidget(new QLabel("行数", central), r, 0);
  form->addWidget(rowsSpin_, r, 1);
  form->addWidget(new QLabel("表数", central), r, 2);
  form->addWidget(tablesSpin_, r, 3);
  form->addWidget(startBtn_, r, 4, 2, 1);
  ++r;
  form->addWidget(new QLabel("批大小", central), r, 0);
  form->addWidget(batchSpin_, r, 1);
  form->addWidget(new QLabel("节流", central), r, 2);
  form->addWidget(throttleSpin_, r, 3);
  form->addWidget(new QLabel("并行", central), r, 4);
  form->addWidget(workersSpin_, r, 5);
  ++r;
  form->addWidget(verifyChk_, r, 0, 1, 2);
  form->addWidget(verifyMode_, r, 2, 1, 2);
  form->addWidget(new QLabel("仅行数=关闭内容校验", central), r, 4, 1, 2);
  ++r;
  form->addWidget(new QLabel("模块", central), r, 0);
  form->addWidget(pgCdcChk_, r, 1);
  form->addWidget(repairChk_, r, 2);
  form->addWidget(metricsChk_, r, 3);
  form->addWidget(snapshotChk_, r, 4);
  form->addWidget(resumeChk_, r, 5);
  form->setColumnStretch(1, 2);
  form->setColumnStretch(3, 2);
  root->addLayout(form);

  auto makeDbGroup = [&](bool source, const QString& title) -> QGroupBox* {
    auto* box = new QGroupBox(title, central);
    auto* grid = new QGridLayout(box);
    grid->setHorizontalSpacing(8);
    grid->setVerticalSpacing(6);
    auto* type = source ? sourceType_ : targetType_;
    grid->addWidget(new QLabel("类型", box), 0, 0);
    grid->addWidget(type, 0, 1);
    auto* host = new QLineEdit(box);
    host->setPlaceholderText("127.0.0.1");
    host->setText("127.0.0.1");
    auto* port = new QLineEdit(box);
    port->setPlaceholderText("3306");
    auto* user = new QLineEdit(box);
    user->setPlaceholderText("用户名");
    auto* pass = new QLineEdit(box);
    pass->setPlaceholderText("密码");
    pass->setEchoMode(QLineEdit::Password);
    auto* db = new QLineEdit(box);
    db->setPlaceholderText("数据库名");
    grid->addWidget(new QLabel("主机", box), 1, 0);
    grid->addWidget(host, 1, 1);
    grid->addWidget(new QLabel("端口", box), 1, 2);
    grid->addWidget(port, 1, 3);
    grid->addWidget(new QLabel("用户名", box), 2, 0);
    grid->addWidget(user, 2, 1);
    grid->addWidget(new QLabel("密码", box), 2, 2);
    grid->addWidget(pass, 2, 3);
    grid->addWidget(new QLabel("库名", box), 3, 0);
    grid->addWidget(db, 3, 1);
    auto* test = new QPushButton(source ? "测试源连接" : "测试目标连接", box);
    auto* state = new QLabel("未连接", box);
    state->setStyleSheet("color:#8b9bb4;font-size:11px;");
    grid->addWidget(test, 3, 2);
    grid->addWidget(state, 3, 3);
    grid->setColumnStretch(1, 2);
    grid->setColumnStretch(3, 2);
    if (source) {
      srcHost_ = host; srcPort_ = port; srcUser_ = user; srcPass_ = pass; srcDb_ = db;
      testSrcBtn_ = test; srcState_ = state;
    } else {
      tgtHost_ = host; tgtPort_ = port; tgtUser_ = user; tgtPass_ = pass; tgtDb_ = db;
      testTgtBtn_ = test; tgtState_ = state;
    }
    return box;
  };

  auto* connRow = new QHBoxLayout;
  connRow->addWidget(makeDbGroup(true, "源数据库"));
  connRow->addWidget(makeDbGroup(false, "目标数据库"));
  root->addLayout(connRow);

  connect(sourceType_, QOverload<int>::of(&QComboBox::currentIndexChanged), this,
          [this](int) { updateConnectionDefaults(true); });
  connect(targetType_, QOverload<int>::of(&QComboBox::currentIndexChanged), this,
          [this](int) { updateConnectionDefaults(false); });
  connect(testSrcBtn_, &QPushButton::clicked, this, &MainWindow::onTestSource);
  connect(testTgtBtn_, &QPushButton::clicked, this, &MainWindow::onTestTarget);
  updateConnectionDefaults(true);
  updateConnectionDefaults(false);
  updateConnectionEnabled();

  // 表选择
  auto* tableBox = new QGroupBox("表选择（勾选要迁移的表）", central);
  auto* tableLayout = new QVBoxLayout(tableBox);
  tableList_ = new QListWidget(tableBox);
  tableList_->setFixedHeight(180);
  tableLayout->addWidget(tableList_);
  auto* tableBtns = new QHBoxLayout;
  loadTablesBtn_ = new QPushButton("从源库加载表", tableBox);
  allTablesBtn_ = new QPushButton("全选", tableBox);
  noneTablesBtn_ = new QPushButton("全不选", tableBox);
  tableBtns->addWidget(loadTablesBtn_);
  tableBtns->addWidget(allTablesBtn_);
  tableBtns->addWidget(noneTablesBtn_);
  tableBtns->addStretch();
  tableLayout->addLayout(tableBtns);
  root->addWidget(tableBox);
  connect(loadTablesBtn_, &QPushButton::clicked, this, &MainWindow::onLoadTables);
  connect(allTablesBtn_, &QPushButton::clicked, this, &MainWindow::onSelectAllTables);
  connect(noneTablesBtn_, &QPushButton::clicked, this, &MainWindow::onSelectNoneTables);

  // 进度条
  progress_ = new QProgressBar(central);
  progress_->setRange(0, 1000);
  progress_->setValue(0);
  progress_->setFormat("0.0%");
  if (flow_) flow_->reset();
  root->addWidget(progress_);

  // 指标卡片
  auto* cards = new QHBoxLayout;
  rowsVal_ = makeValueLabel(central);
  speedVal_ = makeValueLabel(central);
  etaVal_ = makeValueLabel(central);
  errVal_ = makeValueLabel(central);
  verifyVal_ = makeValueLabel(central);

  cards->addWidget(makeCard("已迁移 / 总行数", rowsVal_, central));
  cards->addWidget(makeCard("吞吐 rows/s", speedVal_, central));
  cards->addWidget(makeCard("预计剩余", etaVal_, central));
  cards->addWidget(makeCard("错误", errVal_, central));
  cards->addWidget(makeCard("校验", verifyVal_, central));
  root->addLayout(cards);

  srcDst_ = new QLabel("—", central);
  srcDst_->setStyleSheet("color:#8b9bb4;font-size:12px;");
  root->addWidget(srcDst_);

  // 迁移流程动画：由 Metrics 的真实状态/进度驱动
  flow_ = new MigrationView(central);
  root->addWidget(flow_);

  // 图表
  chart_ = new SparkChart(central);
  root->addWidget(chart_);

  // 表进度
  table_ = new QTableWidget(0, 5, central);
  table_->setHorizontalHeaderLabels({"表名", "状态", "已迁移", "总数", "进度"});
  table_->horizontalHeader()->setSectionResizeMode(0, QHeaderView::Stretch);
  table_->horizontalHeader()->setSectionResizeMode(4, QHeaderView::Stretch);
  table_->verticalHeader()->setVisible(false);
  table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
  table_->setFixedHeight(320);
  table_->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
  root->addWidget(table_);

  // 日志
  log_ = new QPlainTextEdit(central);
  log_->setReadOnly(true);
  log_->setMaximumBlockCount(5000);
  log_->setFixedHeight(320);
  log_->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
  root->addWidget(log_);

  // 整页滚动：窗口较小时像网页一样向下滚，表状态和日志保持在页面中
  auto* scroll = new QScrollArea(this);
  scroll->setWidgetResizable(true);
  scroll->setFrameShape(QFrame::NoFrame);
  scroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
  scroll->setWidget(central);
  setCentralWidget(scroll);
  loadVerifyConfig();
}

void MainWindow::setRunning(bool running) {
  running_ = running;
  startBtn_->setEnabled(!running);
  startBtn_->setText(running ? "迁移中…" : "开始迁移");
  rowsSpin_->setEnabled(!running);
  tablesSpin_->setEnabled(!running);
  batchSpin_->setEnabled(!running);
  throttleSpin_->setEnabled(!running);
  workersSpin_->setEnabled(!running);
  if (verifyMode_) verifyMode_->setEnabled(!running && verifyChk_->isChecked());
  if (tableList_) tableList_->setEnabled(!running);
  if (loadTablesBtn_) loadTablesBtn_->setEnabled(!running);
  if (allTablesBtn_) allTablesBtn_->setEnabled(!running);
  if (noneTablesBtn_) noneTablesBtn_->setEnabled(!running);
  updateConnectionEnabled();
}

void MainWindow::loadModuleConfig() {
  QJsonObject cfg;
  const QStringList cands = {"config/modules.json", "../config/modules.json",
                             "../../config/modules.json"};
  for (const auto& p : cands) {
    QFile f(p);
    if (f.open(QIODevice::ReadOnly)) {
      cfg = QJsonDocument::fromJson(f.readAll()).object();
      break;
    }
  }
  auto set = [&](QCheckBox* c, const char* n) {
    const bool avail = mig::module_compiled(n);
    c->setChecked(avail && cfg.value(n).toBool(true));
    c->setEnabled(avail);
    if (!avail) c->setToolTip("未编译");
  };
  set(pgCdcChk_, "pg_cdc");
  set(repairChk_, "repair");
  set(metricsChk_, "metrics");
  set(snapshotChk_, "snapshot");
  set(resumeChk_, "resume");
}

void MainWindow::saveModuleConfig() const {
  QJsonObject o;
  o["pg_cdc"] = pgCdcChk_->isChecked();
  o["repair"] = repairChk_->isChecked();
  o["metrics"] = metricsChk_->isChecked();
  o["snapshot"] = snapshotChk_->isChecked();
  o["resume"] = resumeChk_->isChecked();
  QString path = "config/modules.json";
  if (!QFile::exists(path)) {
    if (QFile::exists("../config/modules.json")) path = "../config/modules.json";
    else if (QFile::exists("../../config/modules.json")) path = "../../config/modules.json";
  }
  QFile f(path);
  if (f.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
    f.write(QJsonDocument(o).toJson(QJsonDocument::Indented));
  }
}

void MainWindow::loadVerifyConfig() {
  QString path = "config/verify.json";
  if (!QFile::exists(path)) {
    if (QFile::exists("../config/verify.json")) path = "../config/verify.json";
    else if (QFile::exists("../../config/verify.json"))
      path = "../../config/verify.json";
  }
  QString mode = "local";
  QFile f(path);
  if (f.open(QIODevice::ReadOnly)) {
    const QJsonObject o = QJsonDocument::fromJson(f.readAll()).object();
    mode = o.value("mode").toString("local");
  }
  int idx = verifyMode_->findData(mode);
  if (idx < 0) idx = 0;
  verifyMode_->setCurrentIndex(idx);
  verifyMode_->setEnabled(verifyChk_->isChecked());
}

void MainWindow::saveVerifyConfig() const {
  QJsonObject o;
  o["mode"] = verifyMode_->currentData().toString();
  QString path = "config/verify.json";
  if (!QFile::exists(path)) {
    if (QFile::exists("../config/verify.json")) path = "../config/verify.json";
    else if (QFile::exists("../../config/verify.json"))
      path = "../../config/verify.json";
  }
  QFile f(path);
  if (f.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
    f.write(QJsonDocument(o).toJson(QJsonDocument::Indented));
  }
}

QString MainWindow::dsnFor(const QString& host, const QString& port, const QString& user,
                            const QString& password, const QString& database) const {
  return QString("host=%1;port=%2;user=%3;password=%4;db=%5")
      .arg(host.trimmed(), port.trimmed(), user.trimmed(), password, database.trimmed());
}

void MainWindow::updateConnectionDefaults(bool source) {
  auto* type = source ? sourceType_ : targetType_;
  auto* port = source ? srcPort_ : tgtPort_;
  auto* user = source ? srcUser_ : tgtUser_;
  auto* state = source ? srcState_ : tgtState_;
  if (!type || !port || !user) return;
  const QString kind = type->currentData().toString();
  QString defaultPort;
  QString defaultUser;
  if (kind == "mysql") { defaultPort = "3306"; defaultUser = "root"; }
  else if (kind == "pg") { defaultPort = "5432"; defaultUser = "postgres"; }
  else if (kind == "og") { defaultPort = "5432"; defaultUser = "gaussdb"; }
  else if (kind == "mssql") { defaultPort = "1433"; defaultUser = "sa"; }
  else if (kind == "oracle") { defaultPort = "1521"; defaultUser = "system"; }
  if (!defaultPort.isEmpty()) {
    port->setText(defaultPort);
    if (user->text().trimmed().isEmpty() ||
        user->text() == "root" || user->text() == "postgres" ||
        user->text() == "gaussdb" || user->text() == "sa" || user->text() == "system") {
      user->setText(defaultUser);
    }
  }
  if (state) state->setText(kind == "sim" ? "模拟模式" : "未连接");
  updateConnectionEnabled();
}

void MainWindow::updateConnectionEnabled() {
  const bool editable = !running_;
  const bool sourceReal = sourceType_ && sourceType_->currentData().toString() != "sim";
  const bool targetReal = targetType_ && targetType_->currentData().toString() != "sim";
  if (sourceType_) sourceType_->setEnabled(editable);
  if (targetType_) targetType_->setEnabled(editable);
  for (QLineEdit* field : {srcHost_, srcPort_, srcUser_, srcPass_, srcDb_}) {
    if (field) field->setEnabled(editable && sourceReal);
  }
  for (QLineEdit* field : {tgtHost_, tgtPort_, tgtUser_, tgtPass_, tgtDb_}) {
    if (field) field->setEnabled(editable && targetReal);
  }
  if (testSrcBtn_) testSrcBtn_->setEnabled(editable && sourceReal);
  if (testTgtBtn_) testTgtBtn_->setEnabled(editable && targetReal);
}

bool MainWindow::buildConnectionOptions(mig::Options& o, bool need_source, bool need_target,
                                        QString& error) {
  if (!sourceType_ || !targetType_) {
    error = "连接控件未初始化";
    return false;
  }
  const QString sk = sourceType_->currentData().toString();
  const QString tk = targetType_->currentData().toString();
  o.source_kind = sk.toStdString();
  o.target_kind = tk.toStdString();
  o.mode = (sk + "2" + tk).toStdString();
  o.pg_source_uses_source = (sk == "pg" || sk == "og");
  o.opengauss = (tk == "og");

  auto check = [&](bool source) -> bool {
    const QString kind = source ? sk : tk;
    if (!(source ? need_source : need_target) || kind == "sim") return true;
    const QString label = source ? "源库" : "目标库";
    QLineEdit* host = source ? srcHost_ : tgtHost_;
    QLineEdit* user = source ? srcUser_ : tgtUser_;
    QLineEdit* db = source ? srcDb_ : tgtDb_;
    if (!host || host->text().trimmed().isEmpty()) {
      error = label + "主机不能为空";
      return false;
    }
    if (!user || user->text().trimmed().isEmpty()) {
      error = label + "用户名不能为空";
      return false;
    }
    if (!db || db->text().trimmed().isEmpty()) {
      error = label + "数据库名不能为空";
      return false;
    }
    return true;
  };
  if (!check(true) || !check(false)) return false;

  if (need_source && sk != "sim") {
    o.source = dsnFor(srcHost_->text(), srcPort_->text(), srcUser_->text(),
                      srcPass_->text(), srcDb_->text()).toStdString();
  }
  if (need_target && tk != "sim") {
    o.target = dsnFor(tgtHost_->text(), tgtPort_->text(), tgtUser_->text(),
                      tgtPass_->text(), tgtDb_->text()).toStdString();
  }
  return true;
}

void MainWindow::testConnection(bool source) {
  if (running_) return;
  mig::Options o;
  QString error;
  if (!buildConnectionOptions(o, source, !source, error)) {
    appendLog("[error] " + error);
    return;
  }
  const QString kind = source ? sourceType_->currentData().toString()
                              : targetType_->currentData().toString();
  QLabel* state = source ? srcState_ : tgtState_;
  if (kind == "sim") {
    if (state) state->setText("模拟模式");
    appendLog(QString(source ? "源" : "目标") + "使用 sim 模式，无需连接");
    return;
  }
  if (state) {
    state->setText("连接中…");
    state->setStyleSheet("color:#4cc9f0;font-size:11px;");
  }
  QApplication::setOverrideCursor(Qt::WaitCursor);
  mig::Status st;
  bool ok = false;
  QString detail;
  if (source) {
    auto conn = mig::make_source(o, st);
    if (!conn) {
      detail = QString::fromStdString(st.str());
    } else {
      mig::Status cs = conn->connect();
      ok = cs.ok();
      detail = ok ? QString::fromStdString(conn->describe())
                  : QString::fromStdString(cs.str());
    }
  } else {
    auto conn = mig::make_target(o, st);
    if (!conn) {
      detail = QString::fromStdString(st.str());
    } else {
      mig::Status cs = conn->connect();
      ok = cs.ok();
      detail = ok ? QString::fromStdString(conn->describe())
                  : QString::fromStdString(cs.str());
      conn->close();
    }
  }
  QApplication::restoreOverrideCursor();
  if (state) {
    state->setText(ok ? "已连接" : "连接失败");
    state->setStyleSheet(ok ? "color:#3ddc97;font-size:11px;"
                            : "color:#ff5d73;font-size:11px;");
  }
  appendLog((ok ? "[ok] " : "[error] ") + QString(source ? "源库: " : "目标库: ") + detail);
}

void MainWindow::onTestSource() { testConnection(true); }
void MainWindow::onTestTarget() { testConnection(false); }

void MainWindow::onLoadTables() {
  if (running_) return;
  mig::Options o;
  QString error;
  if (!buildConnectionOptions(o, true, false, error)) {
    appendLog("[error] " + error);
    return;
  }
  if (o.source_kind == "sim") {
    tableList_->clear();
    auto* item = new QListWidgetItem("sim 模式无需选择表");
    item->setFlags(Qt::NoItemFlags);
    tableList_->addItem(item);
    appendLog("sim 模式无需选择表");
    return;
  }
  mig::Status st;
  auto src = mig::make_source(o, st);
  if (!src) {
    appendLog("[error] 源端: " + QString::fromStdString(st.str()));
    return;
  }
  mig::Status cs = src->connect();
  if (!cs.ok()) {
    if (srcState_) {
      srcState_->setText("连接失败");
      srcState_->setStyleSheet("color:#ff5d73;font-size:11px;");
    }
    appendLog("[error] 连接源库: " + QString::fromStdString(cs.str()));
    return;
  }
  if (srcState_) {
    srcState_->setText("已连接");
    srcState_->setStyleSheet("color:#3ddc97;font-size:11px;");
  }
  std::vector<std::string> tables;
  mig::Status ls = src->list_tables(tables);
  if (!ls.ok()) {
    appendLog("[error] 读取表: " + QString::fromStdString(ls.str()));
    return;
  }
  tableList_->clear();
  for (const auto& t : tables) {
    auto* item = new QListWidgetItem(QString::fromStdString(t));
    item->setFlags(item->flags() | Qt::ItemIsUserCheckable);
    item->setCheckState(Qt::Checked);
    tableList_->addItem(item);
  }
  appendLog("已加载 " + QString::number((int)tables.size()) + " 张表");
}

void MainWindow::onSelectAllTables() {
  if (!tableList_) return;
  for (int i = 0; i < tableList_->count(); ++i)
    tableList_->item(i)->setCheckState(Qt::Checked);
}

void MainWindow::onSelectNoneTables() {
  if (!tableList_) return;
  for (int i = 0; i < tableList_->count(); ++i)
    tableList_->item(i)->setCheckState(Qt::Unchecked);
}

void MainWindow::onStart() {
  if (running_) return;

  mig::Options o;
  QString connectionError;
  if (!buildConnectionOptions(o, true, true, connectionError)) {
    appendLog("[error] " + connectionError);
    return;
  }
  if (metrics_) { delete metrics_; metrics_ = nullptr; }
  metrics_ = new mig::Metrics();
  metrics_->mode = o.mode;
  o.batch_size = batchSpin_->value();
  o.throttle_ms = throttleSpin_->value();
  o.workers = workersSpin_->value();
  o.sim_rows = rowsSpin_->value();
  o.sim_tables = tablesSpin_->value();
  o.do_verify = verifyChk_->isChecked();
  const QString vmode = verifyMode_->currentData().toString();
  if (vmode == "remote") {
    o.checksum = true;
    o.checksum_batch_bytes = 8 * 1024 * 1024;
  } else if (vmode == "count_only") {
    o.checksum = false;
    o.checksum_batch_bytes = 0;
  } else {
    o.checksum = true;
    o.checksum_batch_bytes = 2 * 1024 * 1024;
  }
  saveVerifyConfig();
  o.type_map_path = findTypeMap().toStdString();
  if (o.source_kind == "pg" || o.source_kind == "og") {
    if (o.target_kind == "mysql")
      o.type_map_path = "config/type_map.pg2mysql.json";
  } else if (o.source_kind == "mysql" && o.target_kind == "mysql") {
    o.type_map_path = "config/type_map.mysql.json";
  }
  o.consistent_snapshot = snapshotChk_->isChecked();
  o.resume = resumeChk_->isChecked();
  o.repair = repairChk_->isChecked();
  o.only_tables.clear();
  const bool sim_source = (o.source_kind == "sim");
  if (!sim_source && tableList_ && tableList_->count() > 0) {
    for (int i = 0; i < tableList_->count(); ++i) {
      auto* item = tableList_->item(i);
      if (item->checkState() == Qt::Checked)
        o.only_tables.push_back(item->text().toStdString());
    }
    if (o.only_tables.empty()) {
      appendLog("[error] 请至少勾选一张要迁移的表");
      return;
    }
  }
  if (!pgCdcChk_->isChecked()) o.disabled_modules.push_back("pg_cdc");
  if (!repairChk_->isChecked()) o.disabled_modules.push_back("repair");
  if (!metricsChk_->isChecked()) o.disabled_modules.push_back("metrics");
  if (!snapshotChk_->isChecked()) o.disabled_modules.push_back("snapshot");
  if (!resumeChk_->isChecked()) o.disabled_modules.push_back("resume");
  if (o.consistent_snapshot) { o.workers = 1; o.pk_parallel = false; }
  if (o.resume) o.pk_parallel = false;
  saveModuleConfig();

  mig::TypeMap tm;
  mig::Status ts = tm.load(o.type_map_path);
  if (!ts.ok()) {
    appendLog("[fatal] 类型映射: " + QString::fromStdString(ts.str()));
    return;
  }

  mig::Status s1;
  auto src = mig::make_source(o, s1);
  if (!src) {
    appendLog("[fatal] 源端: " + QString::fromStdString(s1.str()));
    return;
  }
  mig::Status s2;
  auto tgt = mig::make_target(o, s2);
  if (!tgt) {
    appendLog("[fatal] 目标端: " + QString::fromStdString(s2.str()));
    return;
  }

  log_->clear();
  table_->setRowCount(0);
  progress_->setValue(0);
  if (flow_) flow_->reset();
  appendLog("开始迁移: " + QString::fromStdString(o.mode));
  appendLog("type map: " + QString::fromStdString(o.type_map_path));
  setRunning(true);

  mig::Metrics* mm = metrics_;
  worker_ = std::thread([o, tm, src, tgt, mm]() mutable {
    mig::Status rc = mig::run_migration(o, tm, *src, *tgt, *mm);
    if (rc.ok() && o.do_verify) {
      mig::run_verify(o, *src, *tgt, *mm);
    }
    if (o.repair) {
      mig::Status rr = mig::run_repair(o, *src, *tgt, *mm);
      if (!rr.ok()) mm->log("[error] repair: " + rr.str());
    }
    mig::write_log_file(*mm, o.out_dir);
  });
  worker_.detach();

  timer_->start();
}

void MainWindow::onTick() {
  if (!metrics_) return;

  const QByteArray statusBytes = QByteArray::fromStdString(metrics_->status_json());
  const QJsonObject o = QJsonDocument::fromJson(statusBytes).object();

  const double pct = o.value("percent").toDouble();
  progress_->setValue((int)(pct * 10.0));
  progress_->setFormat(QString::number(pct, 'f', 1) + "%");

  rowsVal_->setText(fmtNum((long long)o.value("rows_done").toDouble()) + " / " +
                    fmtNum((long long)o.value("rows_total").toDouble()));
  speedVal_->setText(QString::number((long long)o.value("rows_per_sec").toDouble()));
  etaVal_->setText(o.value("running").toBool()
                       ? fmtDur(o.value("eta").toDouble())
                       : QStringLiteral("—"));

  const int errs = (int)o.value("errors").toDouble();
  errVal_->setText(QString::number(errs));
  errVal_->setStyleSheet(errs > 0
                             ? "font-size:22px;font-weight:700;color:#ff5d73;"
                             : "font-size:22px;font-weight:700;color:#3ddc97;");

  const QJsonObject v = o.value("verify").toObject();
  if (v.value("running").toBool()) verifyVal_->setText("校验中");
  else if (v.value("done").toBool())
    verifyVal_->setText(v.value("mismatch").toDouble() > 0 ? "失败" : "通过");
  else verifyVal_->setText("—");

  const QString phase = o.value("phase").toString();
  phase_->setText(phase);
  const bool finished = o.value("finished").toBool();
  if (finished) {
    const bool ok = !v.value("done").toBool() || v.value("mismatch").toDouble() == 0;
    phase_->setObjectName(ok ? "badgeOk" : "badgeErr");
  } else if (o.value("running").toBool()) {
    phase_->setObjectName("badgeRun");
  } else {
    phase_->setObjectName("badge");
  }
  phase_->style()->unpolish(phase_);
  phase_->style()->polish(phase_);

  srcDst_->setText(QString::fromStdString(metrics_->source_desc) + "  →  " +
                   QString::fromStdString(metrics_->target_desc));

  // 表
  const QJsonArray tables =
      QJsonDocument::fromJson(QByteArray::fromStdString(metrics_->tables_json())).array();
  table_->setRowCount(tables.size());
  for (int i = 0; i < tables.size(); ++i) {
    const QJsonObject t = tables[i].toObject();
    const QString name = t.value("name").toString();
    const QString state = t.value("state").toString();
    const long long done = (long long)t.value("done").toDouble();
    const long long total = (long long)t.value("total").toDouble();
    const double p = t.value("percent").toDouble();

    auto* c0 = new QTableWidgetItem(name);
    auto* c1 = new QTableWidgetItem(state);
    auto* c2 = new QTableWidgetItem(fmtNum(done));
    auto* c3 = new QTableWidgetItem(fmtNum(total));
    auto* c4 = new QTableWidgetItem(QString::number(p, 'f', 1) + "%");
    if (state == "done") c1->setForeground(QColor("#3ddc97"));
    else if (state == "running") c1->setForeground(QColor("#4cc9f0"));
    else if (state == "failed") c1->setForeground(QColor("#ff5d73"));
    table_->setItem(i, 0, c0);
    table_->setItem(i, 1, c1);
    table_->setItem(i, 2, c2);
    table_->setItem(i, 3, c3);
    table_->setItem(i, 4, c4);
  }

  if (flow_) flow_->setState(o, tables);

  // 事件
  const QJsonArray events =
      QJsonDocument::fromJson(QByteArray::fromStdString(metrics_->events_json())).array();
  QStringList lines;
  for (const auto& e : events) lines << e.toString();
  const QString joined = lines.join("\n");
  if (joined != log_->toPlainText()) {
    log_->setPlainText(joined);
    log_->verticalScrollBar()->setValue(log_->verticalScrollBar()->maximum());
  }

  // 吞吐曲线
  const QJsonArray series =
      QJsonDocument::fromJson(QByteArray::fromStdString(metrics_->series_json())).array();
  std::vector<std::pair<double, int64_t>> pts;
  pts.reserve(series.size());
  for (const auto& s : series) {
    const QJsonArray pair = s.toArray();
    if (pair.size() == 2) {
      pts.emplace_back(pair[0].toDouble(), (int64_t)pair[1].toDouble());
    }
  }
  chart_->setData(pts);

  if (finished && running_) {
    setRunning(false);
    timer_->stop();
    appendLog("—— 迁移结束 ——");
  }
}
