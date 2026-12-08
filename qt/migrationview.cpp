#include "migrationview.h"

#include <QFont>
#include <QLinearGradient>
#include <QPainter>
#include <QPainterPath>
#include <QPen>
#include <QRadialGradient>

#include <algorithm>
#include <cmath>

namespace {
QString compact(qint64 value) {
  if (value >= 1000000000LL) return QString::number(value / 1000000000.0, 'f', 1) + "B";
  if (value >= 1000000LL) return QString::number(value / 1000000.0, 'f', 1) + "M";
  if (value >= 1000LL) return QString::number(value / 1000.0, 'f', 1) + "k";
  return QString::number(value);
}
}  // namespace

MigrationView::MigrationView(QWidget* parent) : QWidget(parent) {
  setMinimumHeight(168);
  setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
  timer_.setInterval(40);
  connect(&timer_, &QTimer::timeout, this, &MigrationView::advance);
  timer_.start();
}

void MigrationView::reset() {
  tables_.clear();
  percent_ = 0.0;
  rowsDone_ = 0;
  rowsTotal_ = 0;
  rowsPerSec_ = 0;
  errors_ = 0;
  running_ = false;
  finished_ = false;
  verifyRunning_ = false;
  verifyDone_ = false;
  verifyMismatch_ = 0;
  sourceDesc_.clear();
  targetDesc_.clear();
  update();
}

void MigrationView::advance() {
  phase_ += 0.045;
  if (phase_ > 1000.0) phase_ = 0.0;
  if (running_ || verifyRunning_ || !finished_) update();
}

void MigrationView::setState(const QJsonObject& status, const QJsonArray& tables) {
  percent_ = status.value("percent").toDouble();
  rowsDone_ = static_cast<long long>(status.value("rows_done").toDouble());
  rowsTotal_ = static_cast<long long>(status.value("rows_total").toDouble());
  rowsPerSec_ = static_cast<long long>(status.value("rows_per_sec").toDouble());
  errors_ = static_cast<int>(status.value("errors").toDouble());
  running_ = status.value("running").toBool();
  finished_ = status.value("finished").toBool();
  sourceDesc_ = status.value("source").toString();
  targetDesc_ = status.value("target").toString();
  const QJsonObject verify = status.value("verify").toObject();
  verifyRunning_ = verify.value("running").toBool();
  verifyDone_ = verify.value("done").toBool();
  verifyMismatch_ = static_cast<int>(verify.value("mismatch").toDouble());

  tables_.clear();
  for (const auto& value : tables) {
    const QJsonObject item = value.toObject();
    TableState table;
    table.name = item.value("name").toString();
    table.state = item.value("state").toString();
    table.percent = item.value("percent").toDouble();
    table.done = static_cast<long long>(item.value("done").toDouble());
    table.total = static_cast<long long>(item.value("total").toDouble());
    tables_.push_back(table);
  }
  update();
}

QString MigrationView::phaseText() const {
  if (verifyRunning_) return QStringLiteral("校验中");
  if (running_) return QStringLiteral("迁移中");
  if (finished_) return verifyMismatch_ > 0 ? QStringLiteral("校验失败") : QStringLiteral("已完成");
  if (percent_ <= 0.0) return QStringLiteral("等待开始");
  return QStringLiteral("已暂停");
}

QString MigrationView::currentTable() const {
  for (const auto& table : tables_) {
    if (table.state == "running") return table.name;
  }
  for (auto it = tables_.rbegin(); it != tables_.rend(); ++it) {
    if (it->state == "done") return it->name;
  }
  return tables_.isEmpty() ? QStringLiteral("—") : tables_.front().name;
}

void MigrationView::paintEvent(QPaintEvent*) {
  QPainter painter(this);
  painter.setRenderHint(QPainter::Antialiasing, true);
  painter.setRenderHint(QPainter::TextAntialiasing, true);

  const QRectF area = rect().adjusted(1, 1, -1, -1);
  QLinearGradient bg(area.topLeft(), area.bottomRight());
  bg.setColorAt(0.0, QColor("#0f182b"));
  bg.setColorAt(1.0, QColor("#111f35"));
  painter.setPen(QPen(QColor("#203553"), 1));
  painter.setBrush(bg);
  painter.drawRoundedRect(area, 12, 12);

  const QRectF source(18, 26, 178, 86);
  const QRectF target(width() - 196, 26, 178, 86);
  const QRectF lane(source.right() + 16, 26, target.left() - source.right() - 32, 86);

  auto drawNode = [&](const QRectF& rect, const QString& label, const QString& value,
                      const QColor& accent) {
    QLinearGradient node(rect.topLeft(), rect.bottomRight());
    node.setColorAt(0.0, QColor("#16263f"));
    node.setColorAt(1.0, QColor("#101c30"));
    painter.setBrush(node);
    painter.setPen(QPen(accent, 1));
    painter.drawRoundedRect(rect, 9, 9);
    QFont small = painter.font();
    small.setPointSize(8);
    painter.setFont(small);
    painter.setPen(QColor("#8ea6c8"));
    painter.drawText(rect.adjusted(12, 10, -12, -56), Qt::AlignLeft | Qt::AlignVCenter, label);
    QFont valueFont = painter.font();
    valueFont.setPointSize(10);
    valueFont.setBold(true);
    painter.setFont(valueFont);
    painter.setPen(QColor("#e9f0ff"));
    painter.drawText(rect.adjusted(12, 30, -12, -22), Qt::AlignLeft | Qt::AlignVCenter,
                     value.isEmpty() ? QStringLiteral("—") : value);
    QFont detail = painter.font();
    detail.setPointSize(7);
    detail.setBold(false);
    painter.setFont(detail);
    painter.setPen(QColor("#6f87a8"));
    painter.drawText(rect.adjusted(12, 56, -12, -8), Qt::AlignLeft | Qt::AlignVCenter,
                     phaseText());
  };
  drawNode(source, QStringLiteral("SOURCE / 源库"),
           sourceDesc_.isEmpty() ? QStringLiteral("source") : sourceDesc_, QColor("#2f8fbd"));
  drawNode(target, QStringLiteral("TARGET / 目标库"),
           targetDesc_.isEmpty() ? QStringLiteral("target") : targetDesc_, QColor("#2bbf8a"));

  // lane and animated packets
  const QPointF left(source.right() + 15, 69);
  const QPointF right(target.left() - 15, 69);
  painter.setPen(QPen(QColor("#233a5d"), 2, Qt::DashLine));
  painter.drawLine(left, right);
  for (int i = 0; i < 5; ++i) {
    double t = std::fmod(phase_ * 0.12 + i * 0.2, 1.0);
    double x = left.x() + (right.x() - left.x()) * t;
    double alpha = 0.25 + 0.55 * std::sin(t * 3.1415926);
    painter.setBrush(QColor(76, 201, 240, static_cast<int>(alpha * 255)));
    painter.setPen(Qt::NoPen);
    painter.drawEllipse(QPointF(x, left.y()), 3.5, 3.5);
  }

  // stage chips
  const QStringList stages = {QStringLiteral("抽取"), QStringLiteral("传输"),
                              QStringLiteral("写入"), QStringLiteral("校验")};
  int activeStage = 0;
  if (verifyRunning_ || verifyDone_) activeStage = 3;
  else if (finished_) activeStage = 3;
  else if (percent_ >= 70.0) activeStage = 2;
  else if (percent_ > 5.0) activeStage = 1;
  QFont chip = painter.font();
  chip.setPointSize(8);
  chip.setBold(true);
  painter.setFont(chip);
  double chipW = 62.0;
  double gap = (lane.width() - chipW * stages.size()) / std::max(1, static_cast<int>(stages.size()) - 1);
  for (int i = 0; i < stages.size(); ++i) {
    QRectF box(lane.left() + i * (chipW + gap), 116, chipW, 26);
    if (i == activeStage && (running_ || verifyRunning_)) {
      QRadialGradient glow(box.center(), 35);
      glow.setColorAt(0.0, QColor(76, 201, 240, 65));
      glow.setColorAt(1.0, QColor(76, 201, 240, 0));
      painter.setPen(Qt::NoPen);
      painter.setBrush(glow);
      painter.drawRoundedRect(box.adjusted(-8, -5, 8, 5), 12, 12);
    }
    painter.setPen(QPen(i <= activeStage ? QColor("#4cc9f0") : QColor("#2a405f"), 1));
    painter.setBrush(i <= activeStage ? QColor("#16324a") : QColor("#121f34"));
    painter.drawRoundedRect(box, 8, 8);
    painter.setPen(i <= activeStage ? QColor("#c9efff") : QColor("#6680a2"));
    painter.drawText(box, Qt::AlignCenter, stages.at(i));
  }

  // table token / current table
  QFont title = painter.font();
  title.setPointSize(9);
  title.setBold(true);
  painter.setFont(title);
  painter.setPen(QColor("#dbe8ff"));
  painter.drawText(QRectF(lane.left(), 4, lane.width(), 18), Qt::AlignCenter,
                   QStringLiteral("当前表  ") + currentTable());
  QFont metric = painter.font();
  metric.setPointSize(8);
  metric.setBold(false);
  painter.setFont(metric);
  painter.setPen(QColor("#8fa8c8"));
  const QString metrics = QStringLiteral("%1 / %2 rows   ·   %3 rows/s   ·   %4%")
                              .arg(compact(rowsDone_), compact(rowsTotal_))
                              .arg(compact(rowsPerSec_))
                              .arg(QString::number(percent_, 'f', 1));
  painter.drawText(QRectF(lane.left(), 88, lane.width(), 18), Qt::AlignCenter, metrics);
  if (errors_ > 0) {
    painter.setPen(QColor("#ff7b8f"));
    painter.drawText(QRectF(lane.left(), 142, lane.width(), 16), Qt::AlignCenter,
                     QStringLiteral("错误 %1 · 请查看日志").arg(errors_));
  }
  painter.setPen(QColor("#5d7698"));
  QFont foot = painter.font();
  foot.setPointSize(7);
  painter.setFont(foot);
  painter.drawText(QRectF(18, 142, width() - 36, 16), Qt::AlignRight,
                   running_ ? QStringLiteral("LIVE") : (finished_ ? QStringLiteral("FINAL") : QString()));
}
