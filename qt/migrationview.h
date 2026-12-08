#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <QTimer>
#include <QVector>
#include <QWidget>

// Live migration flow: source -> pipeline -> target, driven by Metrics JSON.
class MigrationView : public QWidget {
  Q_OBJECT

 public:
  explicit MigrationView(QWidget* parent = nullptr);
  void reset();
  void setState(const QJsonObject& status, const QJsonArray& tables);

 protected:
  void paintEvent(QPaintEvent* event) override;

 private:
  struct TableState {
    QString name;
    QString state;
    double percent = 0.0;
    long long done = 0;
    long long total = 0;
  };

  void advance();
  QString phaseText() const;
  QString currentTable() const;

  QTimer timer_;
  QVector<TableState> tables_;
  double phase_ = 0.0;
  double percent_ = 0.0;
  long long rowsDone_ = 0;
  long long rowsTotal_ = 0;
  long long rowsPerSec_ = 0;
  int errors_ = 0;
  bool running_ = false;
  bool finished_ = false;
  bool verifyRunning_ = false;
  bool verifyDone_ = false;
  int verifyMismatch_ = 0;
  QString sourceDesc_;
  QString targetDesc_;
};
